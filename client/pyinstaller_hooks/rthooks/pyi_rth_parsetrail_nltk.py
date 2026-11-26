"""Override the contributed eager NLTK runtime hook: no corpora or startup import.

The client uses only corpus-free tokenizers, imported when Similar is requested.
Keep a nonempty rthooks.dat registration so PyInstaller selects this hook instead
of the contributed hook that imports NLTK on every application startup.
"""
