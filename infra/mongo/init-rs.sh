#!/usr/bin/env bash
set -euo pipefail

echo "Waiting for MongoDB primary readiness..."
until mongosh --host mongo:27017 --quiet --eval "db.adminCommand('ping').ok" >/dev/null 2>&1; do
  sleep 2
done

mongosh --host mongo:27017 --quiet <<'EOF'
try {
  const status = rs.status();
  if (status.ok === 1) {
    print("Replica set rs0 already initialized.");
  }
} catch (err) {
  print("Initializing replica set rs0...");
  rs.initiate({
    _id: "rs0",
    members: [{ _id: 0, host: "mongo:27017" }]
  });
}
EOF

echo "Waiting for PRIMARY election..."
until mongosh --host mongo:27017 --quiet --eval "db.hello().isWritablePrimary" | grep -q true; do
  sleep 1
done
echo "MongoDB replica set rs0 is PRIMARY and ready for ACID transactions."
