#!/usr/bin/env python3
"""Guard Monica's role/storage/auth/backup contracts without decrypting secrets.

Uses only Python stdlib so the existing CI runner needs no extra installation.
Kustomize's rendered JSON/YAML is separately schema validated by repository CI.
"""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "apps/monica/manifests"


# Text guards pin safety choices; the existing independent Kustomize +
# kubeconform checks validate the semantic rendered resource structure.
def require(file, *needles):
    text = (PATH / file).read_text()
    for needle in needles:
        assert needle in text, f"{file}: required contract missing: {needle}"
    return text


config = require("configmap.yaml", "APP_ENV: production", "APP_DEBUG: 'false'",
                 "APP_URL: https://monica.thegriffiths.ca",
                 "MONICA_SELF_HOSTED: 'true'", "MAIL_MAILER: log",
                 "MAIL_LOG_CHANNEL: stderr", "APP_TRUSTED_PROXIES: 10.42.0.0/16",
                 "LARAVEL_CLOUDFLARE_ENABLED: 'false'",
                 "SESSION_SECURE_COOKIE: 'true'", "QUEUE_CONNECTION: database")
assert "TRUSTED_PROXIES: '*'" not in config
app = require("deployment.yaml", "type: Recreate", "replicas: 1",
              "name: web", "name: queue", "name: scheduler",
              "runAsUser: 33", "fsGroup: 33", "automountServiceAccountToken: false",
              "claimName: monica-storage-encrypted", "queue.sh", "cron.sh")
assert app.count("ghcr.io/monicahq/monica:main-apache@sha256:") == 3
assert "monica-pgdata" not in app
scripts = require("startup.yaml", "entrypoint.sh apache-checked",
                  "http://127.0.0.1/up", "monica:setup --build --force",
                  "php artisan migrate --force", "php artisan db:seed --force",
                  "php artisan config:cache", 'exec "$1"')
assert scripts.index("http://127.0.0.1/up") < scripts.index("monica:setup --build --force")
require("postgres-deployment.yaml", "image: postgres:18.6", "k8up.io/backupcommand:",
        'PGDATABASE="$POSTGRES_DB"', "pg_dump --clean --if-exists --no-owner --no-acl",
        "claimName: monica-pgdata-encrypted")
pvc = require("pvc.yaml", "k8up.io/backup: 'false'", "k8up.io/backup: 'true'")
assert pvc.count("storageClassName: longhorn-encrypted") == 2
assert pvc.count("Prune=false,Delete=false") == 2
require("k8up-schedule.yaml", "bucket: naku-k8up/monica", "runAsUser: 33",
        "name: backup-pod")
require("networkpolicy.yaml", "name: default-deny", "name: newt-to-web",
        "kubernetes.io/metadata.name: newt", "app.kubernetes.io/name: newt",
        "name: db-from-app", "name: app-to-db", "name: dns", "port: 6443")
secret = require("secret.sops.yaml", "Prune=false,Delete=false", "sops:",
                 "APP_KEY: ENC[AES256_GCM", "DB_PASSWORD: ENC[AES256_GCM",
                 "POSTGRES_PASSWORD: ENC[AES256_GCM")
assert "AGE-SECRET-KEY-" not in secret
# Validate every startup shell program, without executing it.
# Extract literal YAML scalars from the intentionally simple startup ConfigMap.
current, lines = None, []
count = 0
for line in scripts.splitlines() + ["  end: sentinel"]:
    if line.startswith("  ") and not line.startswith("    "):
        if current is not None:
            if current != "remoteip.conf":
                subprocess.run(["sh", "-n"], input="\n".join(lines), text=True,
                               check=True)
                count += 1
        current = line.strip().split(":", 1)[0] if line.endswith("|") else None
        lines = []
    elif current is not None and line.startswith("    "):
        lines.append(line[4:])
assert count == 3, f"Expected three startup shell programs, checked {count}"
print("Monica auth/storage/roles/backup/network contracts and 3 shell scripts passed.")
