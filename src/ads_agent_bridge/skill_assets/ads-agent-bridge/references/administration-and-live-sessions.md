# Administration and live sessions

Use this reference only for setup, repair, diagnosis, add-on upgrades, or checking live ADS DE/DDS profiles.

Start read-only:

```text
ads-agent doctor --no-ping
ads-agent instances list
ads-agent profiles
```

Run `ads-agent setup` only when setup or repair is in scope. With multiple ADS installations, pass an explicit `--ads-root` or select the default with `ads-agent instances use <instance-id>`.

Install or upgrade the DE/DDS add-on (automatically prunes stale `.py` files from previous versions):

```text
ads-agent addon install
ads-agent addon status
```

After restarting ADS DE or DDS, right-click in any schematic, layout, symbol, workspace tree, or DDS window and click **`Copy for AI`** to copy a `[ADS · ...](eda://c/<id>)` link backed by `<ads_data_dir>/contexts/<id>.json`.

Resolve persisted context references via Runtime (`eda.context`) without waking or polling live ADS. Keep proprietary manuals and customer workspace data outside public repositories.
