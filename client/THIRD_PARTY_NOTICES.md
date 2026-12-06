# Third-party notices

ParseTrail is distributed under the MIT License. Its desktop packages also
contain the following separately licensed components.

## Qt for Python and Qt

- PySide6 Essentials/Addons 6.11.2 (including Qt PDF/PDF Widgets) and Shiboken6 6.11.2
- Copyright The Qt Company Ltd. and other contributors
- License selected for this distribution: GNU Lesser General Public License
  version 3.0 (the packages also offer GPL and commercial alternatives)
- Project source: <https://code.qt.io/cgit/pyside/pyside-setup.git/>
- Qt 6.11.2 source: <https://download.qt.io/archive/qt/6.11/6.11.2/submodules/>

A copy of the LGPLv3 is installed in `licenses/LGPL-3.0.txt`. ParseTrail uses
the unmodified shared libraries supplied by the official PySide6 wheels. In a
Windows installation those libraries remain separate under
`_internal/PySide6`; the macOS application has the equivalent separate
frameworks in its application bundle. Nothing in ParseTrail's license or
installer forbids reverse engineering for the purpose of debugging a modified
version of those LGPL-covered libraries.

Qt and PySide include additional third-party components under their own
licenses. The authoritative component notices and corresponding source are
available from the Qt source link above for the bundled Qt 6.11.2 release.
Qt PDF additionally embeds PDFium and its third-party components. Its
[licensing inventory](https://doc.qt.io/qt-6/qtpdf-licensing.html) links their
component notices; the corresponding versioned Qt source remains authoritative
for distributed builds.

## Account history charts

PyQtGraph 0.14.0 is included for local two-dimensional account history charts.
It uses the existing PySide6 and NumPy runtime; no additional Qt binding is bundled.
PyQtGraph is distributed under the MIT License; its upstream copyright and terms
are included in `licenses/pyqtgraph-LICENSE.txt`.
The package's CET colour-map attribution/licence is retained in
`licenses/pyqtgraph-colormaps-LICENSE.txt` for bundles collecting its optional data.
Project source: <https://github.com/pyqtgraph/pyqtgraph/tree/pyqtgraph-0.14.0>.

## Offline description matching dependencies

The following unmodified Python packages are included for local text processing.
NLTK uses corpus-free tokenization; no downloaded NLTK corpora are distributed.

| Component | Version | License | Included license |
| --- | --- | --- | --- |
| NLTK | 3.10.4 | Apache-2.0 | `licenses/nltk-LICENSE.txt` |
| Click | 8.5.1 | BSD-3-Clause | `licenses/click-LICENSE.txt` |
| defusedxml | 0.7.1 | Python Software Foundation License | `licenses/defusedxml-LICENSE.txt` |
| regex | 2026.11.25 | Apache-2.0 and CNRI-Python | `licenses/regex-LICENSE.txt` |
| tqdm | 4.70.1 | MPL-2.0 and MIT | `licenses/tqdm-LICENSE.txt` |

The included upstream license texts contain the corresponding copyright notices
and terms. Package sources: <https://pypi.org/project/nltk/>,
<https://pypi.org/project/click/>, <https://pypi.org/project/defusedxml/>,
<https://pypi.org/project/regex/> and <https://pypi.org/project/tqdm/>.
