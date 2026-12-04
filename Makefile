# ==============================================================================
# Gerenciamento do Banco de Dados — PostgreSQL + Docker Compose
# ==============================================================================
#
# Uso:
#   make backup                           — Cria backup com timestamp em Scripts/
#   make restore                          — Restaura o backup mais recente
#   make restore FILE=Scripts/arq.sql     — Restaura arquivo específico
#   make list-backups                     — Lista backups disponíveis
#
# ==============================================================================

DB_SERVICE    := db
DB_NAME       := db
DB_USER       := postgres
BACKUP_DIR    := Scripts
COMPOSE       := docker compose

# Detecta automaticamente o backup mais recente
LATEST_BACKUP := $(shell ls -t $(BACKUP_DIR)/backup_*.sql 2>/dev/null | head -1)

# FILE pode ser passado via CLI: make restore FILE=Scripts/arquivo.sql
# Se não passado, usa o mais recente
FILE ?= $(LATEST_BACKUP)

.PHONY: backup restore list-backups help

# ------------------------------------------------------------------------------
help:
	@echo ""
	@echo "  make backup                           — Cria backup com timestamp"
	@echo "  make restore                          — Restaura o backup mais recente"
	@echo "  make restore FILE=Scripts/arq.sql     — Restaura arquivo específico"
	@echo "  make list-backups                     — Lista backups disponíveis"
	@echo ""

# ------------------------------------------------------------------------------
# BACKUP
# ------------------------------------------------------------------------------
backup:
	@mkdir -p $(BACKUP_DIR)
	@BACKUP_FILE="$(BACKUP_DIR)/backup_$(DB_NAME)_$$(date +%Y%m%d_%H%M%S).sql"; \
	echo ">>> Verificando se o container '$(DB_SERVICE)' está rodando..."; \
	$(COMPOSE) ps $(DB_SERVICE) | grep -q "Up" || { echo "ERRO: Container '$(DB_SERVICE)' não está rodando. Execute: docker compose up db -d"; exit 1; }; \
	echo ">>> Criando backup: $$BACKUP_FILE"; \
	$(COMPOSE) exec -T $(DB_SERVICE) pg_dump -U $(DB_USER) $(DB_NAME) > "$$BACKUP_FILE" || { echo "ERRO: Falha ao criar backup."; rm -f "$$BACKUP_FILE"; exit 1; }; \
	echo ">>> Backup criado com sucesso!"; \
	ls -lh "$$BACKUP_FILE"

# ------------------------------------------------------------------------------
# RESTORE
# ------------------------------------------------------------------------------
restore:
	@if [ -z "$(FILE)" ]; then \
		echo "ERRO: Nenhum backup encontrado em $(BACKUP_DIR)/"; \
		echo "      Use: make restore FILE=Scripts/nome_do_arquivo.sql"; \
		exit 1; \
	fi
	@test -f "$(FILE)" || { echo "ERRO: Arquivo não encontrado: $(FILE)"; exit 1; }
	@echo ""
	@echo ">>> Arquivo de restore : $(FILE)"
	@echo ">>> Banco de destino   : $(DB_NAME)"
	@echo ""
	@echo ">>> Parando container 'web'..."
	@$(COMPOSE) stop web
	@echo ">>> Encerrando conexões ativas com '$(DB_NAME)'..."
	@$(COMPOSE) exec -T $(DB_SERVICE) psql -U $(DB_USER) postgres \
		-c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$(DB_NAME)' AND pid <> pg_backend_pid();" \
		-q
	@echo ">>> Dropando banco '$(DB_NAME)'..."
	@$(COMPOSE) exec -T $(DB_SERVICE) psql -U $(DB_USER) postgres \
		-c "DROP DATABASE IF EXISTS $(DB_NAME);"
	@echo ">>> Recriando banco '$(DB_NAME)'..."
	@$(COMPOSE) exec -T $(DB_SERVICE) psql -U $(DB_USER) postgres \
		-c "CREATE DATABASE $(DB_NAME) OWNER $(DB_USER);"
	@echo ">>> Restaurando dados (pode levar alguns segundos)..."
	@$(COMPOSE) exec -T $(DB_SERVICE) psql -U $(DB_USER) $(DB_NAME) < "$(FILE)" \
		|| { echo "ERRO: Falha durante o restore. Verifique o arquivo e tente novamente."; $(COMPOSE) start web; exit 1; }
	@echo ">>> Reiniciando container 'web'..."
	@$(COMPOSE) start web
	@echo ">>> Resetando sequences do banco de dados..."
	@$(COMPOSE) exec -w /app/leads web python manage.py sqlsequencereset \
		chats clients salesmanagement bankmanagement blog distributions \
		pages precadastro providers trainings website api \
		| $(COMPOSE) exec -T $(DB_SERVICE) psql -U $(DB_USER) $(DB_NAME) -q
	@echo ""
	@echo ">>> Restore concluído com sucesso!"
	@echo ""

# ------------------------------------------------------------------------------
# LIST
# ------------------------------------------------------------------------------
list-backups:
	@echo ""
	@echo "Backups disponíveis em $(BACKUP_DIR)/:"
	@echo ""
	@ls -lht $(BACKUP_DIR)/backup_*.sql 2>/dev/null || echo "  Nenhum backup encontrado."
	@echo ""
