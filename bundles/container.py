"""Image preparation for application containers on SEED networks."""

import shlex


def prepare_image(container, image, user=None, dockerfile_lines=()):
    """Prepare networking as root; optionally run the application as its user."""
    packages = (
        'RUN if ! command -v ip >/dev/null || ! command -v ping >/dev/null; then '
        'if command -v apk >/dev/null; then apk add --no-cache iproute2 iputils; '
        'elif command -v apt-get >/dev/null; then apt-get update && '
        'apt-get install -y --no-install-recommends iproute2 iputils-ping && '
        'rm -rf /var/lib/apt/lists/*; '
        'else echo "Network tools are missing and the image has no supported package manager" >&2; exit 1; fi; fi'
    )
    lines = ['FROM ' + image, 'USER root', 'ARG DEBIAN_FRONTEND=noninteractive', packages]
    if user:
        lines.append(
            'RUN if command -v apk >/dev/null; then apk add --no-cache su-exec; '
            'elif ! command -v runuser >/dev/null; then apt-get update && '
            'apt-get install -y --no-install-recommends util-linux && rm -rf /var/lib/apt/lists/*; fi')
        username, group = user.split(':')
        container.setFile('/application-start.sh', '#!/bin/sh\nset -eu\n'
                          'if command -v su-exec >/dev/null; then\n'
                          '    exec su-exec ' + shlex.quote(user) + ' "$@"\n'
                          'fi\nexec runuser -u ' + shlex.quote(username) +
                          ' -g ' + shlex.quote(group) + ' -- "$@"\n')
    lines.extend(dockerfile_lines)
    if hasattr(container, 'setDockerfileLines'):
        container.setDockerfileLines(lines)
        return

    # The published SeedEmu 2.0.0 package lacks the setter. Keep its
    # staged-file and Compose behavior when providing custom Dockerfile lines.
    def generate_dockerfile():
        container._service['privileged'] = True
        image = container._service.pop('image', '')
        assert image, f"Container {container.getHostname()!r} has no base image."
        files = [container._addFile(path, content) for path, content in container._files.items()]
        return '\n'.join([*lines, *files]) + '\n'

    container._generateDockerfile = generate_dockerfile
