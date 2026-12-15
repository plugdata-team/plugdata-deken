# PlugDataDekenServer
Server that hosts all available packages for Pd's deken server.

This branch contains the updater script, `update.py`. It needs only Python 3.8+ and no third-party packages:

```
python3 update.py [--out result] [--jobs 8] [--server https://deken.puredata.info]
```

A daily GitHub Action runs it and publishes the `xml/` and `bin/` output to the [main](https://github.com/timothyschoen/PlugDataDekenServer/tree/main) branch. The `bin` files are JUCE ValueTree binary streams, which is what plugdata reads, and the `xml` files are the same trees in JUCE's XML format for debugging.
