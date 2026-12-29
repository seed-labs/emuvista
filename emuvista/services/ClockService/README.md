# ClockService

Install one clock per emulated world. [H99](../../../examples/H99_virtual_world/)
binds the clock to its own internal host in AS150, without a published port.

```python
from seedemu.core import Action, Binding, Filter
from emuvista.services.ClockService import ClockService

clock = ClockService()
clock.install('clock')
emu.addLayer(clock)
emu.addBinding(Binding('clock', action=Action.NEW,
                       filter=Filter(asn=150, nodeName='clock', ip='10.150.0.55')))
```

The clock runs at real-time speed in UTC. Clients use the following HTTP endpoints.

| Endpoint | Response |
| --- | --- |
| `GET /time` | One JSON object with an ISO 8601 `time` field |
| `GET /ticks` | One JSON object per line, immediately on connection and every 60 seconds thereafter |

E99 selects the clock with `agents.setClock(emu.getLayer('ClockService'))`.
AgentService calls `clock.getURL()` during installation, once all SEED bindings
have been resolved.

AgentService uses the clock for resident cognition and notifications. ShopService
uses it for order creation times when available. The clock leaves container
system clocks and native DSH scheduling unchanged.
