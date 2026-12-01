FROM factory-env-click:cf19179e8e2f-b12e38fe
RUN UV_OFFLINE=0 UV_PYTHON_DOWNLOADS=never uv sync --locked --no-cache --no-default-groups --group tests-random
