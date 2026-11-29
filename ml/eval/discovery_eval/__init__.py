"""Evaluation harness for Discovery's column classifier: rules vs rules + a local model.

Run from `backend/` with the backend's uv environment:

    uv run python ../ml/eval/run_discovery.py --help

See docs/evaluation.md for the protocol (held out by database, frozen test split, no tuning
on test) and the committed results under backend/app/modules/discovery/eval_results/.
"""
