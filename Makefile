run-unsloth:
	docker run -d --name unsloth-service \
	--restart unless-stopped \
	--gpus all \
	--network host \
	-v "$(shell pwd)":/workspace/work \
	-u 0 \
	--entrypoint /bin/bash \
	unsloth/unsloth \
	-c "pip install --upgrade pip && pip install fastapi uvicorn python-multipart && python /workspace/work/backend/model_server.py"

see-unsloth:
	docker logs -f unsloth-service

stop-unsloth:
	docker stop unsloth-service
	docker rm unsloth-service

# Reinicia unsloth-service sin perder el contenedor. 'docker restart' deja a veces sin limpiar la
# unidad temporal de systemd del contenedor ("...scope was already loaded or has a fragment file");
# aqui se hace stop -> borrar los restos en /run/systemd/transient -> daemon-reload -> start.
# Pide la contrasena de sudo.
restart-unsloth:
	@ID=$$(docker inspect unsloth-service --format '{{.Id}}') && \
	docker stop unsloth-service && \
	sudo rm -f /run/systemd/transient/docker-$$ID.scope && \
	sudo rm -rf /run/systemd/transient/docker-$$ID.scope.d && \
	sudo systemctl daemon-reload && \
	docker start unsloth-service && \
	echo "unsloth-service reiniciado. Sigue el arranque con: make see-unsloth"

rebuild-ocr:
	docker build -f Dockerfile.app -t soldocr-app .

# Hardened: runs as the owner of the data folders (not root), without Linux capabilities and with limits.
# (The user must own soldocr_data/ and backend/processed/: ~/ocr is owned by operador, uid 1000.)
run-ocr:
	mkdir -p soldocr_data
	docker run -d \
	--restart unless-stopped \
	--network host \
	--user "$(shell id -u):$(shell id -g)" \
	--cap-drop ALL \
	--security-opt no-new-privileges:true \
	--pids-limit 512 \
	--memory 16g \
	-v "$(shell pwd)/backend/processed":/app/backend/processed \
	-v "$(shell pwd)/soldocr_data":/app/backend/data \
	--name soldocr-app \
	soldocr-app

see-ocr:
	docker logs -f soldocr-app

stop-ocr:
	docker stop soldocr-app
	docker rm soldocr-app

# Reinicia soldocr-app (corta tambien cualquier OCR que siga en segundo plano). 'docker restart' falla a
# veces con "...scope was already loaded or has a fragment file"; aqui se limpian los restos de systemd.
# Pide la contrasena de sudo.
restart-ocr:
	@ID=$$(docker inspect soldocr-app --format '{{.Id}}') && \
	docker stop soldocr-app && \
	sudo rm -f /run/systemd/transient/docker-$$ID.scope && \
	sudo rm -rf /run/systemd/transient/docker-$$ID.scope.d && \
	sudo systemctl daemon-reload && \
	docker start soldocr-app && \
	echo "soldocr-app reiniciado. Sigue el arranque con: make see-ocr"

# User Management
# Usage: make add-user USER=gresel PASS=password
add-user:
	docker exec -it soldocr-app python manage_users.py add $(USER) $(PASS)

# Usage: make list-users
list-users:
	docker exec -it soldocr-app python manage_users.py list

# Usage: make reset-pass USER=gresel PASS=newpassword
reset-pass:
	docker exec -it soldocr-app python manage_users.py add $(USER) $(PASS)

# Usage: make delete-user USER=gresel
delete-user:
	docker exec -it soldocr-app python manage_users.py delete $(USER)



