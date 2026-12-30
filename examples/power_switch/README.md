# Power Switch Example

Demonstrates a minimal binary control protocol with:

- `ENABLE`, `DISABLE`, `SET_LEVEL`, `QUERY_STATE` commands
- `ACK` (`OK=0`, `INVALID_STATE=1`, `SEQ_CONFLICT=2`) and `STATUS` (`mode`, `level`, `apply_count`) responses
- 4 regression scenarios: `happy_path`, `lost_ack`, `duplicate`, and `invalid_transition`

Run against the virtual reference device:

```bash
wirecontract validate examples/power_switch/contract.yaml
wirecontract run examples/power_switch/contract.yaml --transport virtual
```

Run against the C99 reference adapter:

```bash
wirecontract run examples/power_switch/contract.yaml \
  --transport subprocess \
  --target build/c_adapter/wc_device
```
