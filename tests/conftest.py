"""M22.4: the existing consultant tests exercise the governed model-written SQL path (they script that SQL, including deliberately wrong SQL). The product computes
plans the reviewed operators cover itself; tests of that path construct the consultation with operators=True explicitly."""
import os

os.environ.setdefault("QA_REVIEWED_OPERATORS", "0")
