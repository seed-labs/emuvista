# EmuVista

Digital-world services and agents built on [SEED Emulator](https://github.com/seed-labs/seed-emulator).
Agents run inside the simulated network and interact with world services through local tools.
See the [EmuVista architecture](docs/agent-service/architecture.md) for how residents,
agent frameworks, and the digital world interact.

- [persona](emuvista/persona/) generates resident profiles, interviews and personal wikis.
- [AgentSoul](emuvista/agentsoul/): resident cognition, memory, emotions and needs.
- [services](emuvista/services/): native SEED service layers, including [ClockService](emuvista/services/ClockService/) and [AgentService](emuvista/services/AgentService/).
- [bundles](emuvista/bundles/): external application containers on SEED networks.
- [examples](examples/): single-system examples and the shared H99 world.
- [map](map/) builds shared geographic bases for EmuVistaSim experiments.
- [experiments](experiments/): agents and tasks built on those worlds.
- [docker_images](docker_images/): customized application image build inputs.
- [docs](docs/): design and development notes.

[H99](examples/H99_virtual_world/) combines email, payment, banks, a marketplace,
domain registration with DNS hosting, cloud storage, chat and stocks.
[H98](examples/H98_virtual_company/) deploys company applications on H00's AS164
campus, starting with CloudDriveService. See the [company software research](docs/virtual-company-research.md).
[E99](experiments/E99_virtual_world_with_agents/) adds five residents to H99 using
DeepSeek Harness by default or LangChain with `--framework langchain`.
Configure your model connection in the experiment's `.env`.

Requires a working SEED Emulator installation, Python dependencies from
`requirements.txt`, and Docker. Individual examples document additional images.

[Example smoke tests](tests/README.md) check compilation, image builds, and startup
locally and in GitHub Actions.

Licensed under [GPL-3.0](LICENSE).
