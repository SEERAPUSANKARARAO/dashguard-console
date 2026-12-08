# DashGuard Console (read-only web app), packaged for a free container host such as Render.
# Serves the two frozen datasets (runs/full, runs/hard) that are also in the public GitHub repo.
# No API keys, no network access at run time, no write access to the data.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/mpl

RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user pyproject.toml constraints.txt ./
COPY --chown=user dashguard ./dashguard
# Same pinned versions as the main Dockerfile; only the web extra is needed here.
RUN pip install --no-cache-dir -c constraints.txt -e ".[web]"

# Owned by root on purpose: the app user can read the data but cannot change it.
COPY runs ./runs
USER user

# Hosts such as Render pass the port in $PORT; 7860 is the default when it is not set.
EXPOSE 7860
CMD ["sh", "-c", "exec python3 -m dashguard serve --runs runs --host 0.0.0.0 --port ${PORT:-7860}"]
