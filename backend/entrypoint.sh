#!/bin/sh
# Fix permissions on the uploads volume (runs as root before dropping to dmsuser)
mkdir -p /app/uploads
chown -R dmsuser:dmsuser /app/uploads

# Switch to dmsuser and execute the main command
exec su-exec dmsuser "$@"
