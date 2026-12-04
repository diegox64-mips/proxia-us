#!/bin/bash
set -e

echo "=== Iniciando setup do Django em produção ==="

# Migrations rodam sob um advisory lock do Postgres para que, quando há mais
# de uma réplica subindo ao mesmo tempo, só uma execute o `migrate` de fato —
# as demais ficam bloqueadas na aquisição do lock e, ao entrarem, não têm
# mais nada pendente para aplicar. Isso evita duas réplicas tentando criar o
# mesmo índice/tabela em paralelo (erro de unique constraint em pg_class).
echo "1. Aplicando migrations (com lock entre réplicas)..."
./leads/manage.py shell -c "
from django.db import connection
from django.core.management import call_command

LOCK_ID = 727271  # id arbitrário e fixo, usado só para serializar o migrate

with connection.cursor() as cursor:
    cursor.execute('SET statement_timeout = 0')
    cursor.execute('SELECT pg_advisory_lock(%s)', [LOCK_ID])
    try:
        call_command('migrate', interactive=False)
    finally:
        cursor.execute('SELECT pg_advisory_unlock(%s)', [LOCK_ID])
"

echo "2. Coletando arquivos estáticos..."
./leads/manage.py collectstatic --noinput || echo "⚠️  collectstatic falhou, mas não é crítico"

echo "=== Setup concluído, iniciando servidor ==="
exec "$@"
