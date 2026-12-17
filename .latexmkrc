# Build everything in build/ so the PDF viewer can find its SyncTeX data.
# Copy only the finished PDF beside main.tex.
$pdf_mode = 1;
$out_dir = 'build';
$aux_dir = 'build';
$out2_dir = '.';
@out2_exts = ('pdf');
$emulate_aux = 1;
$pdflatex = 'pdflatex -synctex=1 -interaction=nonstopmode -halt-on-error -file-line-error %O %S';
@default_files = ('main.tex');
