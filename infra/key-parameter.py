"""A secret on stdin, as an ARM parameters file on stdout, for one parameter of main.bicep.

  vault-get JOURNEY_LOGIN_IP_KEY | python3 infra/key-parameter.py [name]

name is loginIpKey by default; the login IP key must be at least 32 bytes. Written to a file in
/dev/shm that az reads (deploy_main in infra/README.md): the secret is never an argument.
"""

import json
import sys

name = sys.argv[1] if len(sys.argv) > 1 else "loginIpKey"
value = sys.stdin.read().rstrip("\n")
if not value or (name == "loginIpKey" and len(value.encode()) < 32):
    sys.exit(f"key-parameter.py: no value for {name} on stdin")
json.dump(
    {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {name: {"value": value}},
    },
    sys.stdout,
)
