import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User, Group

for username in ('fiscal_teste', 'operador_teste'):
    User.objects.filter(username=username).delete()

fiscal = User.objects.create_user('fiscal_teste', password='teste123')
fiscal.is_staff = True
fiscal.save()
fiscal.groups.add(Group.objects.get(name='Fiscal'))

op = User.objects.create_user('operador_teste', password='teste123')
op.is_staff = True
op.save()
op.groups.add(Group.objects.get(name='Operador'))

for u in User.objects.filter(username__endswith='_teste'):
    grupos = list(u.groups.values_list('name', flat=True))
    print(f'{u.username} -> grupos: {grupos}, is_staff: {u.is_staff}')
