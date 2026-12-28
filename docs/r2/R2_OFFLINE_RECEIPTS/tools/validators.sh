#!/bin/bash
# Documentation, claims, diagram, site and R2 validators on the candidate worktree; output and exit code kept under receipts/offline/validators.
set -u
QR=<QUAL>
W=${1:-<CANDIDATE-REPO>}
export RECEIPTS=$QR/receipts/offline/validators PYTHONDONTWRITEBYTECODE=1
mkdir -p $RECEIPTS; cd $W
Q=$QR/receipts/tools/qrun.sh
ANA=<HOME>/anaconda3/bin/python
$Q check_docs python3 evaluation/tools/check_docs.py
$Q final_claims python3 evaluation/tools/final_claims.py --check
$Q article_trace python3 evaluation/tools/check_article_trace.py
$Q runtime_dependency_map python3 evaluation/tools/runtime_dependency_map.py --check
$Q architecture_diagrams $ANA evaluation/tools/make_architecture_diagrams.py --check
$Q site_build $ANA site/build.py
$Q supplementary_verify python3 -m evaluation.supplementary verify
$Q r2_planning_validator python3 docs/r2/validate_r2_planning.py
git status --short | head -5 > $RECEIPTS/worktree_status_after.txt
