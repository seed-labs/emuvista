# EmuVista

Digital-world services and agents built on [SEED Emulator](https://github.com/seed-labs/seed-emulator).
Agents run inside the simulated network and interact with world services through local tools.

- [services](services/): native SEED service layers, including [AgentService](services/AgentService/).
- [bundles](bundles/): external application containers on SEED networks.
- [examples](examples/): single-system examples and the shared H99 world.
- [experiments](experiments/): agents and tasks built on those worlds.
- [docker_images](docker_images/): customized application image build inputs.
- [docs](docs/): design and development notes.
- [Resident soul workflow](workflows/park-style-interviews/): generate Park-style interviews and wikis for residents of any world.

[H99](examples/H99_virtual_world/) combines email, payment, banks, a marketplace,
domain registration with DNS hosting, cloud storage, chat and stocks.

[H01](examples/H01_mini_internet_with_company/) adds a public site, VPN and segmented
company network to the mini Internet. [H98](examples/H98_virtual_company/) extends
that network with two data centers, a branch office, a standalone wallet and
employee applications. Start with the [business workflows](examples/H98_virtual_company/README.md#try-the-business-workflows)
to follow a payment, refund or job application across systems.

[E99](experiments/E99_virtual_world_with_agents/) adds five agents using a replaceable LangChain
adapter and per-agent tool permissions. Fill the experiment .env with your LLM API.

Requires a working SEED Emulator installation, Python dependencies from
`requirements.txt`, and Docker. Individual examples document additional images.

[Example smoke tests](tests/README.md) check compilation, image builds, and startup
locally and in GitHub Actions.

Licensed under [GPL-3.0](LICENSE).
