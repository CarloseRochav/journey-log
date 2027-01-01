# pg_dump, gpg and a throwaway server for the restore test (spec 06).
# Client and server are 17: pg_dump must be at least the server's major version.
FROM postgres:17

RUN apt-get update \
    && apt-get install --yes --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/*

# Built with ./api as the context, so the restore test runs the same bootstrap as every database
COPY backup/backup.sh backup/restore-test.sh backup/restore.sh backup/checks.sh backup/manifest.sql backup/checks.sql \
     backup/copy-export.sh backup/copy-import.sh \
     /opt/backup/
COPY bootstrap/00_roles.sh /opt/backup/00_roles.sh

# Any user (the host's, or postgres for the throwaway server) can write here
ENV HOME=/tmp
WORKDIR /opt/backup
ENTRYPOINT []
