"""The login IP key on stdin, as an ARM parameters file on stdout, for main.bicep's loginIpKey.

  vault-get JOURNEY_LOGIN_IP_KEY | python3 infra/key-parameter.py

Written to a file in /dev/shm that az reads (with_key in infra/README.md): never an argument.
"""

import json
import sys

key = sys.stdin.read().rstrip("\n")
if len(key.encode()) < 32:
    sys.exit("key-parameter.py: no key of 32 bytes or more on stdin")
json.dump(
    {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {"loginIpKey": {"value": key}},
    },
    sys.stdout,
)
