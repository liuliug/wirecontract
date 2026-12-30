# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| `0.1.x` | Yes       |

## Reporting a Vulnerability

Please do not open a public issue for security vulnerabilities (such as parser buffer overflows, denial-of-service in `c_adapter/`, or unsafe subprocess/YAML handling).

Instead, use GitHub's **Report a vulnerability** private advisory feature on this repository, or contact the maintainer listed in `pyproject.toml`.

## Security Boundaries

- Contracts are parsed with `yaml.safe_load` (rejecting duplicate keys) and validated against JSON Schema; no expression evaluation (`eval`) is performed.
- WireContract never automatically executes commands read from YAML contracts or trace files; `--target` must be explicitly passed by the user on the CLI.
- Trace files may contain raw binary payloads captured from your device. Traces are saved locally only and never uploaded automatically.
