#!/bin/sh
# Rebuild every document in docs/ from its LaTeX source.
#   PDF : xelatex (fonts: 標楷體 + Times New Roman, see fonts.tex)
#   PPTX: slides -> editable PowerPoint, speaker script in the notes (needs node + pptxgenjs + jszip)
#   DOCX: report / scripts -> Word (needs pandoc)
# usage: sh docs/build/build_all.sh [pdf|office|all]   (default: all)
set -e
cd "$(dirname "$0")/.."            # docs/
DOCS=$(pwd)
BUILD=$DOCS/build
WORK=${TMPDIR:-/tmp}/airtaiko_docs; mkdir -p "$WORK/tikz"
what=${1:-all}

tex() {   # tex <dir> <name>
  (cd "$1" && xelatex -interaction=nonstopmode "$2.tex" >/dev/null && xelatex -interaction=nonstopmode "$2.tex" >/dev/null \
     && rm -f "$2".aux "$2".log "$2".nav "$2".out "$2".snm "$2".toc "$2".vrb && echo "  pdf  $1/$2.pdf") \
  || echo "  FAILED $1/$2.tex (see $1/$2.log)"
}

if [ "$what" != office ]; then
  echo "PDF"
  for n in proposal proposal_slides weekly_plan; do tex proposal $n; done
  tex final/report AirTaiko_report
  for n in AirTaiko_slides AirTaiko_slides_detailed AirTaiko_slides_v1; do tex final/slides $n; done
  for n in AirTaiko_script AirTaiko_script_detailed; do tex final/script $n; done
fi

if [ "$what" != pdf ]; then
  echo "PowerPoint"
  for pair in "AirTaiko_slides AirTaiko_script" "AirTaiko_slides_detailed AirTaiko_script_detailed" "AirTaiko_slides_v1 -"; do
    set -- $pair
    python3 "$BUILD/parse_beamer.py" "final/slides/$1.tex" "$WORK/$1.json" "$WORK/tikz" >/dev/null
    python3 "$BUILD/render_tikz.py" "$WORK/tikz"
    if [ "$2" = - ]; then python3 "$BUILD/script_notes.py" "$WORK/$1.json" figures >/dev/null
    else python3 "$BUILD/script_notes.py" "$WORK/$1.json" figures "final/script/$2.tex" >/dev/null; fi
    node "$BUILD/render_pptx.js" "$WORK/$1.json" "final/slides/$1.pptx" "AirTaiko 期末簡報" >/dev/null && echo "  pptx final/slides/$1.pptx"
  done
  echo "Word"
  for f in final/report/AirTaiko_report final/script/AirTaiko_script final/script/AirTaiko_script_detailed; do
    python3 "$BUILD/tex2docx.py" "$f.tex" "$f.docx" "$WORK/$(basename $f)" && echo "  docx $f.docx"
  done
fi
