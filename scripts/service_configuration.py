"""Build managed service configuration without rotating restored identities/secrets."""
import copy
import json
from pathlib import Path
import uuid
import yaml

def tunnel_configuration(settings, previous, folder):
    paths = list(Path(folder).glob('*.json'))
    if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file():
        raise ValueError('Restore exactly one regular named-tunnel credential JSON')
    credentials = json.loads(paths[0].read_text())
    tunnel = str(uuid.UUID(credentials['TunnelID']))
    import base64
    if (not credentials.get('AccountTag') or
            len(base64.b64decode(credentials['TunnelSecret'], validate=True)) != 32):
        raise ValueError('Invalid restored tunnel credentials')
    config = copy.deepcopy(settings)
    config.update(tunnel=tunnel, **{'credentials-file': '/etc/cloudflared/' + paths[0].name})
    if previous:
        if set(previous) - set(config):
            raise ValueError('Unmanaged tunnel settings must be reviewed before rendering')
        if str(previous['tunnel']) != tunnel or previous['credentials-file'] != config['credentials-file']:
            raise ValueError('Refuse to change restored tunnel identity or credentials path')
    rules = config['ingress']
    if rules[-1] != {'service': 'http_status:404'}:
        raise ValueError('A final 404 ingress rule is required')
    return config


def main():
    import sys
    request = json.load(sys.stdin)
    path = Path(request['path'])
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Configuration path must be a regular file')
    previous = yaml.safe_load(path.read_text()) if path.exists() else None
    if request['service'] == 'cloudflared':
        config = tunnel_configuration(request['settings'], previous, path.parent)
    else:
        raise ValueError('Unsupported managed configuration service')
    print(json.dumps({'yaml': yaml.safe_dump(config, sort_keys=False), 'changed': config != previous}))


if __name__ == '__main__':
    main()
