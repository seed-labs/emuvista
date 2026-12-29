# Examples

Use `H**` prefixes for example directories.

[H00_mini_internet](H00_mini_internet/) provides the shared network and DNS.
Import its unrendered emulator instead of copying the topology:

```python
from examples.H00_mini_internet import build_emulator

emu = build_emulator()
# Add services and DNS records, then render and compile.
```

[H99_virtual_world](H99_virtual_world/) combines email, payment, banks, a marketplace, domains, cloud storage, chat and stocks.
[E99](../experiments/E99_virtual_world_with_agents/) adds five agents to H99.

[H01_mini_internet_with_company](H01_mini_internet_with_company/) adds the segmented
company campus, public site, and VPN to the mini Internet.

[H98_virtual_company](H98_virtual_company/) builds the full company on H01,
including public services, a wallet, a partner bank and employee applications.
Run H98 to try the [business workflows](H98_virtual_company/README.md#try-the-business-workflows) manually.
[E98](../experiments/E98_virtual_company_with_agents/) adds 18 DSH employees,
scripted visits and the workforce monitor.

[H23_shop_service](H23_shop_service/) demonstrates multi-vendor shopping with Payment balance and bank-card checkout.

[H24_stock_market](H24_stock_market/) demonstrates three agents trading through Stock Service and QuantReplay, with a dashboard for orders, fills, and holdings.

[H25_social_network_service](H25_social_network_service/) runs Mastodon's development version with five initial users.

[H30_cloud_drive_service](H30_cloud_drive_service/) demonstrates Cloud Drive and file sharing over HTTPS.

[H40_build_map_from_realworld](H40_build_map_from_realworld/) builds an EmuVistaSim map from OpenStreetMap data. Preview it locally in Play or deploy it on AS171 of the compact H00 topology. [E99](../experiments/E99_virtual_world_with_agents/README.md#prepare-the-yuquan-map) adds residents, Shop and Payment to the Yuquan map.
