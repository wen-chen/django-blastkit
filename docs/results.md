# Reading the results page

This guide walks through a django-blastkit results page: what each part shows and how to
select hits and download their sequences. The screenshots come from the
[live demo](https://www.biochen.org/django-blastkit/), which searches zebrafish RefSeq
transcripts, Swiss-Prot, ZFLNC and CRISPRlnc; you can repeat each step there with
"Use example".

## The search form

![The search form with an example sequence](images/search.png)

- Paste one or more sequences in FASTA format, or a single raw sequence. The line under
  the box says how many sequences were read and whether they are nucleotide or protein.
- To load a file, drop it onto the box or click **Load from file**. FASTA and FASTQ files
  are accepted; FASTQ reads are converted to FASTA. The file is read by your browser and
  only its sequences are sent. Compressed (`.gz`) files have to be unpacked first.
- Choose a **Database**. Leave **Program** empty to let django-blastkit pick one that
  suits your sequences and the database (blastn for nucleotide against nucleotide, blastx
  for nucleotide against protein, and so on).
- To search several databases of the same type at once, tick them under **Also search
  other databases** (up to five in all). See [Several databases](#several-databases).
- To compare your sequences with a few sequences of your own instead of a database,
  choose **Sequences I enter (no database)** at the end of the database list and paste
  them (or load a file) into **Target sequences**: up to 100 sequences, 1,000,000 letters
  in total. The program is chosen from the types of both sets, for example tblastn for
  protein queries and nucleotide targets. The results page works as for a database, and
  full sequences can be downloaded; **Edit search** brings back both sets.
- **Advanced options** hold the e-value cut-off, the maximum number of hits, the
  low-complexity filter and the program's scoring options.

A search usually takes a few seconds. Long searches show a waiting page that refreshes by
itself; you can bookmark it and come back later.

## The page at a glance

![A results page: summary, sidebar and graphic summary](images/results.png)

- **At the top**: the database, program and options used, and how long the result is
  kept. **Copy link** copies the page's address: anyone with the link can open the
  result until it expires. **Edit search** opens the form again with the same sequences
  and options, so you can change one setting and search again. **History** lists your
  recent searches (see below).
- **The sidebar** (left) lists the queries with their number of hits; the query in view
  is highlighted, and clicking one jumps to it. Below are the selected hits and all
  downloads. On a narrow screen the sidebar folds into a "Queries and downloads" button.
- **For each query** there are up to four parts: the graphic summary, the length
  distribution, the hit table and the alignments. Click a part's title to open or close
  it; the page remembers the parts you closed.
- **Statistics** (closed at first) has histograms for the whole report.

## Graphic summary

Each row is one hit, in the order of the hit table. The ruler is the query: each box is
one HSP (a matching region) placed where it lies on the query, and a thin line joins the
HSPs of the same hit. In the screenshot above, the first two hits are transcripts of the
same gene, matched exon by exon.

- **Colour** shows the e-value: the darker the box, the lower (better) the e-value. The
  legend under the graphic gives the classes, from E ≤ 1e-100 to E > 1e-3.
- **A small arrow** inside a box marks an HSP on the minus strand (or a negative reading
  frame).
- **Hover** over a box to see the hit, its score, e-value, identity and coordinates.
  **Click** it to go to the alignment.
- The graphic follows the hit table's filters and sort order. It shows the first 100
  hits; click "Show all" for the rest.
- **SVG** and **PNG** save the graphic for a slide or a paper. Every graphic on the page
  has these buttons.

## Hit table

![The hit table filtered for "tp53", with three hits selected; the Gene, RefSeq and Aligned % columns are added by the demo site](images/hit-table.png)

- **Sort** by clicking a column title: the first click puts the best hits first, the
  second reverses the order, and the third returns to BLAST's order.
- **Filter** with the boxes above the table: a maximum e-value, a minimum identity or
  query cover, and text found in the ID or description. "Showing 6 of 50 hits" tells you
  how many rows are left.
- **Select** hits with the check boxes. The box in the title row selects every hit that
  passes the filters. The sidebar shows how many hits are selected and offers their
  downloads. The selection is shared by the table and the alignment cards, and is kept
  when you reload the page.
- Click a hit's **number** to jump to its alignment. The **ID** links to the hit's own
  page when the site has set this up (for example a ZFLNC transcript page or the NCBI
  record).
- Some sites add **their own columns**, such as a gene name or an expression value, and
  links to a genome browser next to each HSP (see the next section). Number columns can
  be sorted, and the text filter also searches these columns. They are included in the
  full table download.

Long descriptions and other long cells are cut short; hover over one to read all of it.
When the table is wider than the window, scroll it sideways. Long tables stay fast: only
the rows near the window are drawn as you scroll.

## Alignments

Each hit has a card with its description, buttons and a diagram of its HSPs, followed by
the alignments. Cards are loaded as you scroll, 25 hits at a time.

![An alignment card with its HSP diagram: a transcript aligned exon by exon to a genomic region](images/hsp-map.png)

**The HSP diagram** has the query on top and the hit below; each band joins an HSP's
region on the query to its region on the hit. Here a transcript is matched exon by exon
to a genomic region, so the bands fan out across the query. On the minus strand the bands
cross over. HSPs are labelled a, b, c... in both the diagram and the alignments; click a
band to jump to its alignment.

![A protein alignment with identical, similar and different residues coloured](images/alignment.png)

**The alignment** is wrapped to the width of the window. Above each HSP are its score,
e-value, identities, positives (protein searches), gaps and strand or frame. Residues are
coloured: identical pairs, similar amino acids (marked `+` in the middle line) and
differences each have their own colour, so mismatches stand out. Turn the colours off
with "Color alignments" in the sidebar. When you copy an alignment, the labels and
coordinates are left out.

Coordinates follow the sequence: on the minus strand the hit coordinates decrease, and in
translated searches (blastx, tblastn) each amino acid spans three nucleotides.

![An alignment card with the site's own columns and a link to NCBI's sequence viewer after the HSP](images/hit-extras.png)

On sites that add their own columns, the card lists them under the hit's description, and
links such as "NCBI viewer" or "Genome browser" after an HSP's numbers open that region
elsewhere.

## Several databases

![The hit table of a search in ZFLNC and RefSeq: a Database column says where each hit comes from](images/databases.png)

When you search several databases, BLAST searches each of them with the same settings,
and the results are combined: for every query, the hits of all databases are ranked by
e-value (then bit score) and the best **Max. hits** are shown. The hit table gets a
**Database** column, and each alignment card names its database.

E-values depend on the size of the database, so **they are computed for each database
separately**: a hit in a small database gets a lower e-value than the same alignment in
a large one. Compare scores rather than e-values across databases.

The hit tables (TSV) are combined in the same way, with the database's key in an extra
last column. BLAST XML, pairwise text and BLAST JSON are BLAST's own formats and are
offered for each database.

## Sequences and downloads

![The Sequence window, with Copy and Download buttons](images/sequence.png)

On each alignment card:

- **Sequence** opens the hit's full sequence in a window, with **Copy** and
  **Download** buttons.
- **FASTA** downloads the full sequence.
- **Alignment** downloads the hit's alignments in FASTA format.

In the sidebar, the same downloads are offered for the **selected hits**, **this query**
(the one in view) and **all queries**:

| Download | Contents |
|---|---|
| Full sequences (FASTA) | The whole hit sequences, taken from the BLAST database |
| Aligned regions (FASTA) | Only the part of each hit that aligned, in the same orientation as the alignment |
| Alignments (FASTA) | Query and hit of each HSP, with gaps, ready for an alignment viewer |
| HSPs (GFF3), HSPs (BED) | Where each HSP lies on the hit sequence, for a genome browser (nucleotide databases only) |

Under **Reports** are the complete results:

| Download | Contents |
|---|---|
| Hit table (TSV) | BLAST's tabular format (`-outfmt 6`), one line per HSP |
| Full table (TSV) | 26 columns with a header row, including descriptions, lengths, strands, frames and query cover; easy to open in a spreadsheet |
| BLAST XML, Pairwise text, BLAST JSON | BLAST+'s own formats, for other programs |

**GFF3 and BED** put the HSPs on the hit (database) sequences, so you can show them in a
genome browser such as IGV, JBrowse or UCSC next to the genome the database was built
from. Each HSP is one line, on the strand of the hit; in GFF3 the HSPs of a hit are
grouped under a `match` line, with the query and its coordinates in `Target`. In BED
the name is the query ID and the HSP (`q1|3b`: hit 3, HSP b), the score is the bit
score (at most 1000), and the e-value and identity follow in two more columns. For
several databases, a `db` attribute or column says where each hit comes from.

Some databases cannot provide full sequences (for example very large ones that were not
built for it). Their full-sequence downloads are then unavailable, and the sidebar says why; aligned
regions and alignments are still available.

## Length distribution and statistics

![Length distribution of the hits, with the query length marked](images/lengths.png)

**Length distribution** (per query, closed at first) shows how long the hits are, each
bar stacked by e-value class, with the query's length marked. It follows the hit table's
filters. It helps to tell full-length matches from partial ones.

![The Statistics section: five histograms](images/statistics.png)

**Statistics** (top of the page, closed at first) has five histograms for all queries or
one of them: the best e-value of each hit, the identity of each HSP, the number of HSPs
per hit, and query coverage per HSP and per hit. Open "Data" under a histogram to see its
numbers as a table.

## Chord diagram

![Chord diagram: two genomic regions (grey) and their top hits, joined by one band per HSP](images/chord.png)

**Chord diagram** (top of the page, closed at first) shows the whole search at once: the
queries in grey, then the first five hits of each query, coloured by query. Each band is
one HSP and joins the matching regions of the query and the hit; the more opaque the
band, the lower its e-value. A band twisted at the hit end is on the minus strand (or a
negative reading frame). A sequence found by several queries appears once and is joined
to each of them.

The length of each arc follows the length of the sequence; very short sequences get a
minimum size so they stay visible. In translated searches, protein lengths are counted
in nucleotides (three per amino acid) so queries and hits are on the same scale.

Hover over a sequence to show only its bands, or over a band for the HSP's numbers.
"Data" lists the same hits as a table. The diagram is drawn for up to 10 queries with
hits and 60 sequences in all; for larger searches it says so.

## Search history

![The History page with three searches, each with Open, Edit search and Remove](images/history.png)

The **History** page (linked next to the search form's title and at the top of the
results) lists the last 20 searches made in your browser: when, with which database and
program, their status and first query, with links to open the results or edit the
search. **Remove** takes a search off the list and **Clear history** empties it; the
results themselves stay available to anyone with their link until they expire. The list
is kept in a cookie of your browser, so another browser or computer has its own; no
login is needed. Searches that have expired drop off the list.

## Dark mode, keyboard and printing

![A results page in dark mode](images/dark.png)

- **Dark mode**: the page, graphics and alignments have dark-theme colours. With the
  default page design they follow your system's light or dark setting; on sites with
  their own design the site decides.
- **Keyboard**: every control can be reached with Tab. In the hit table, Enter on a
  column title sorts, Space ticks a check box, and Esc closes the Sequence window.
  Screen readers announce each graphic's description and the number of hits left by the
  filters.
- **Printing**: the browser's Print command prints the results without the sidebar,
  buttons and filters, opens the parts that were closed, and keeps the colours. Only the
  alignments already loaded on the page are printed, so scroll to the end first if you
  need all of them, or download the pairwise text instead.

Without JavaScript the page still shows the summary, the first 50 hits and the first 10
alignments of each query, and every download.
