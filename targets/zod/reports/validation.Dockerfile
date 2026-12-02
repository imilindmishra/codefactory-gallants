FROM factory-env-zod:e8e206fa33ac-a0d0c9f7
RUN apt-get update && apt-get install -y --no-install-recommends locales && rm -rf /var/lib/apt/lists/* && printf '%s\n' 'en_US.ISO-8859-1 ISO-8859-1' 'en_US.ISO-8859-15 ISO-8859-15' > /etc/locale.gen && locale-gen
