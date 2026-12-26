# Web

`index.html` is one static page that lists the shelves. It has no scripts and loads nothing from elsewhere.

`python3 web/build.py` writes it from the shelf manifests. `python3 web/build.py --check` fails if it is out of date. Do not edit it by hand.
