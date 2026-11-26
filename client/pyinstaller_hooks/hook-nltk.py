"""Package only NLTK's own version file; never collect ambient user corpora."""

from importlib.metadata import distribution

_version = distribution("nltk").locate_file("nltk/VERSION")
datas = [(str(_version), "nltk")] if _version.is_file() else []
hiddenimports = ["nltk.tokenize.regexp"]
