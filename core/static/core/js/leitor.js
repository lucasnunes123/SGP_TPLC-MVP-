/*
 * Estação de leitura (câmara fria e expedição).
 *
 * O leitor de código de barras USB/Bluetooth funciona como um teclado: "digita"
 * o código e aperta Enter. Este script:
 *   - envia cada leitura ao servidor em segundo plano (fetch + JSON);
 *   - processa as leituras em fila, uma de cada vez (o leitor pode disparar
 *     mais rápido do que a resposta do servidor);
 *   - mostra o resultado em verde/vermelho, toca um bipe e mantém o cursor
 *     sempre no campo de leitura;
 *   - avisa a página (evento "leitura") para ela atualizar progresso/listas.
 *
 * Uso: <form class="leitor" data-resultado="#id-da-faixa"> com um campo name="codigo".
 */
(function () {
    'use strict';

    var audio = null;
    function bipe(ok) {
        try {
            audio = audio || new (window.AudioContext || window.webkitAudioContext)();
            var notas = ok ? [[880, 0.08]] : [[220, 0.18], [180, 0.25]];
            var t = audio.currentTime;
            notas.forEach(function (nota) {
                var osc = audio.createOscillator();
                var ganho = audio.createGain();
                osc.type = ok ? 'sine' : 'square';
                osc.frequency.value = nota[0];
                ganho.gain.value = 0.15;
                osc.connect(ganho);
                ganho.connect(audio.destination);
                osc.start(t);
                osc.stop(t + nota[1]);
                t += nota[1] + 0.05;
            });
        } catch (e) { /* sem áudio: segue só com o visual */ }
        if (!ok && navigator.vibrate) { navigator.vibrate([150, 80, 150]); }
    }

    function iniciar(form) {
        var campo = form.querySelector('[name="codigo"]');
        var faixa = document.querySelector(form.dataset.resultado);
        var fila = [];
        var ocupado = false;

        function mostrar(ok, mensagem) {
            if (!faixa) { return; }
            faixa.hidden = false;
            faixa.textContent = mensagem;
            faixa.className = 'leitor-resultado ' + (ok ? 'leitor-ok' : 'leitor-erro');
        }

        function proxima() {
            if (ocupado || !fila.length) { return; }
            ocupado = true;
            var dados = fila.shift();
            fetch(form.action, {
                method: 'POST',
                headers: { 'Accept': 'application/json' },
                body: dados,
                credentials: 'same-origin'
            })
                .then(function (resp) {
                    if (resp.status === 403) { throw new Error('Sem permissão para esta operação.'); }
                    if (!resp.ok) { throw new Error('Erro no servidor (' + resp.status + '). Leia de novo.'); }
                    return resp.json();
                })
                .then(function (resposta) {
                    mostrar(resposta.ok, resposta.mensagem);
                    bipe(resposta.ok);
                    form.dispatchEvent(new CustomEvent('leitura', { detail: resposta }));
                })
                .catch(function (erro) {
                    var msg = erro instanceof TypeError ? 'Sem conexão com o servidor. Leia a caixa de novo.' : erro.message;
                    mostrar(false, msg);
                    bipe(false);
                })
                .then(function () {
                    ocupado = false;
                    proxima();
                });
        }

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            if (!campo.value.trim()) { return; }
            fila.push(new FormData(form));   // copia os valores agora, antes de limpar o campo
            campo.value = '';
            campo.focus();
            proxima();
        });

        // Toque/clique fora de outro controle devolve o foco ao campo de leitura
        document.addEventListener('click', function (e) {
            if (!e.target.closest('input, select, textarea, button, a, label')) { campo.focus(); }
        });
        campo.focus();
    }

    document.querySelectorAll('form.leitor').forEach(iniciar);
})();
