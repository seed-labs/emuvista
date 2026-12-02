"""Persist writable domain-service directories when explicitly requested."""

from pathlib import Path
import shlex


def preserve_directories(node, path, directories):
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    for name, target in directories.items():
        source = root / name
        source.mkdir(exist_ok=True)
        backup = '/opt/domain-state/' + name
        node.addBuildCommandAtEnd('mkdir -p ' + shlex.quote(target) + ' ' + shlex.quote(backup)
                                  + ' && cp -a ' + shlex.quote(target + '/.') + ' ' + shlex.quote(backup + '/'))
        node.addSharedFolder(target, str(source))
        node.insertStartCommand(0, 'if [ ! -f ' + shlex.quote(target + '/.emuvista-state') + ' ]; then '
                                'cp -a ' + shlex.quote(backup + '/.') + ' ' + shlex.quote(target + '/') + '; '
                                'touch ' + shlex.quote(target + '/.emuvista-state') + '; fi')
    node.setLabel('org.emuvista.state-path', str(root))
    node.setLabel('org.emuvista.state-persistent', 'true')
