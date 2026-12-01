FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git init -q . && printf 'VALUE = 1\n' > app.py && git add app.py \
 && git -c user.name=fixture -c user.email=fixture@invalid commit -qm base
