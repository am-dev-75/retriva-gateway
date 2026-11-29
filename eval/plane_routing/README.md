# eval/plane_routing

Evaluation tooling for Spec 050 (capability-grounded multi-plane routing).
See `methodology.md` for the independence rule, the corpus lifecycle and
the gates.

```bash
# from an empty directory, with the gateway sources on PYTHONPATH
PYTHONPATH=<gateway>/src python -P <gateway>/eval/plane_routing/validate_corpus.py
PYTHONPATH=<gateway>/src python -P <gateway>/eval/plane_routing/engine_baseline.py
PYTHONPATH=<gateway>/src python -P <gateway>/eval/plane_routing/replay.py [--fixture F]
```

No tool makes a network, model or store call.
