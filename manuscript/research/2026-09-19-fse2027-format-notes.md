# FSE 2027 (ACM SIGSOFT FSE) Research Track — Format, Template, and Authoring Report

Prepared for a manuscript using `\documentclass[acmsmall,screen,review,anonymous]{acmart}`.
Context date: late 2026. All quotes are verbatim from the cited pages. Unconfirmed items are marked **unverified**.

**Disambiguation:** "FSE 2027" here = *ACM International Conference on the Foundations of Software Engineering*, Shenzhen, China, 12–16 July 2027. There is an unrelated cryptography conference also abbreviated FSE (*Fast Software Encryption*, IACR) — not used anywhere in this report.

---

## 1. Official FSE 2027 Research Track pages

### 1.1 Pages and URLs

| Item | URL |
|---|---|
| Research Papers CFP (authoritative) | https://conf.researchr.org/track/fse-2027/fse-2027-papers |
| Important Dates | https://conf.researchr.org/dates/fse-2027 |
| Conference home | https://conf.researchr.org/home/fse-2027 |
| Submission site (HotCRP) | https://fse2027.hotcrp.com/ |

Note: the Research Track CFP is self-contained on `…/track/fse-2027/fse-2027-papers`; there is **no separate "formatting instructions" page** for the main track ("The following only applies to the main track of FSE. For the other tracks please see the general formatting instructions."). As of this writing the conference lists only four tracks — Industry Papers, Research Papers, Software Engineering Education, Workshops — so there is **no artifact-evaluation track page yet**; the CFP only promises one for accepted papers (see §1.7).

### 1.2 Deadlines (verbatim from CFP table and https://conf.researchr.org/dates/fse-2027)

"Important Dates AoE (UTC-12h)"

| When | Track | What |
|---|---|---|
| Fri 2 Oct 2026 | Research Papers | Full paper submission |
| Mon 14 - Fri 18 Dec 2026 | Research Papers | Author response period |
| Fri 22 Jan 2027 | Research Papers | Initial notification |
| Fri 5 Mar 2027 | Research Papers | Major revision submission |
| Wed 31 Mar 2027 | Research Papers | Final notification |

Also on the CFP: "The official publication date is the date the proceedings are made available in the ACM Digital Library. This date may be up to two weeks prior to the first day of the conference."

### 1.3 Page limits — exact quote

> "At the time of submission, each paper should have no more than 18 pages for all text and figures, plus 4 pages for references. Major revisions should have no more than 20 pages for all text and figures, plus 4 pages for references."

Supporting quote (Open Science Policy): "**This statement will not count towards the page limit for the submission.**" — i.e. the `Data Availability` statement is outside the text page limit.

### 1.4 Required LaTeX template and option line — exact quotes

> "Papers should use the following templates: [Latex](https://portalparts.acm.org/hippo/latex_templates/acmart-primary.zip) or [Word (Mac)]… or [Word (Windows)]… Please consult the ACM proceedings website for more information about the latest versions of the various templates (https://www.acm.org/publications/proceedings-template)."

> "Authors using LaTeX should use the **sample-acmsmall-conf.tex** file (found in the samples folder of the acmart package) with the **acmsmall** option. We also strongly encourage the use of the review, screen, and anonymous options as well. In summary, you want to use:"

```
\documentclass[acmsmall,screen,review,anonymous]{acmart}
```

> "Papers may use either numeric or author-year format for citations. It is a single-column page layout. Submissions that do not comply with the above instructions will be desk rejected without review."

Naming caveat (verified against acmart source, §2.3): the FSE CFP says `sample-acmsmall-conf.tex` while the **current acmart 2.20 sources generate the file as `acmsmall-conf.tex`** (no `sample-` prefix); the class's own User Guide prose and ACM's distributed zip still use the `sample-…` names. Both refer to the same sample. The closest *exact* match to the FSE option line is the `acmsmall` + `submission` sample, whose source literally reads `\documentclass[acmsmall,screen,anonymous,review]{acmart}`.

### 1.5 Anonymity rules — exact quotes (Double-Anonymous Review Process)

> "In order to ensure the fairness of the reviewing process, the FSE 2027 Research Papers Track will employ a double-anonymous review process, where reviewers do not know the identity of authors, and authors do not know the identity of reviewers. The papers submitted must not reveal the authors' identities in any way:"

- "Authors should leave out author names and affiliations from the body of their submission."
- "Authors should ensure that any citation to related work by themselves is written in third person, that is, 'the prior work of XYZ' as opposed to 'our prior work'."
- "Authors should not include URLs to author-revealing sites (tools, datasets). Authors are still encouraged to follow open science principles and submit replication packages, see more details on the open science policy below."
- "Authors should anonymize organization names that might reveal author affiliations, and instead provide the general characteristics of the organizations involved needed to understand the context of the paper."
- "Authors are encouraged to avoid including an acknowledgements section in a paper at submission time."
- "While authors have the right to upload preprints on ArXiV or similar sites, they should avoid specifying that the manuscript was submitted to FSE 2027."
- "Authors should provide a supporting statement on the availability of a replication package (or lack thereof) in their submitted papers in a section named Data Availability after the Conclusion section."

> "The double-anonymous process used is 'heavy', i.e., the paper anonymity will be maintained during all reviewing and discussion periods. In case of major revision, authors must therefore maintain anonymity in their response letter and must provide no additional information that could be author-revealing."

> "Papers that do not comply with the double-anonymous review process will be desk-rejected."

Implication for `\documentclass[…,anonymous]{acmart}`: the `anonymous` option suppresses the author block and adds line numbers; `review` turns on the review ruler/line numbering.

### 1.6 Artifact / data availability expectations (Open Science Policy) — exact quotes

> "The research track of FSE has introduced an open science policy. Openness in science is key to fostering scientific progress via transparency, reproducibility, and replicability. The steering principle is that all research results should be accessible to the public, if possible, and that empirical studies should be reproducible. In particular, we actively support the adoption of open data and open source principles and encourage all contributing authors to disclose (anonymized and curated) data to increase reproducibility and replicability. Upon submission to the research track, authors are asked to make a replication package available to the program committee (via upload of supplemental material or a link to a private or public repository) or to comment on why this is not possible or desirable. Furthermore, authors are asked to indicate whether they intend to make their data publicly available upon acceptance. **We ask authors to provide a supporting statement on the availability of a replication package (or lack thereof) in their submitted papers in a section named Data Availability after the Conclusion section.** This statement will not count towards the page limit for the submission. Be careful that such statements continue to maintain author anonymity."

### 1.7 "Replication package" requirement — exact quotes

> "Submissions that facilitate reproducibility by using available datasets or making the described tools and datasets publicly available are especially encouraged."

> "Authors of accepted papers will be given an opportunity (and encouragement) to submit their data and tools to the separate FSE 2027 artifact evaluation committee."

**Practical reading:** the replication package is **strongly expected but not a hard gate** at submission — you must either provide it (anonymized / private link) or "comment on why this is not possible or desirable", and you must file the *Data Availability* statement after the Conclusion. Artifact evaluation is a separate, post-acceptance, opt-in process.

### 1.8 Other submission policies (selected exact quotes)

- Submission link: https://fse2027.hotcrp.com/
- "Each submission will be reviewed by at least three members of the program committee. The initial decision can be accept, reject or **major revision**."
- Revised submissions must include "a **response letter**".
- ACM Policy on Authorship (released 16 September 2025) applies; GenAI use in *research* (design, experiments, data analysis, code relevant to conclusions) "must be described in detail in the methods section of the Work", while GenAI use for *writing* "ACM no longer requires the disclosure of information regarding the use of AI."
- "Submissions will be checked for fabricated, hallucinated, or unverifiable references. Papers containing confirmed fabricated or hallucinated citations will be desk-rejected without review."
- Open access: "the ACM Council has approved subsidized APC rates for calendar year 2027, which are USD500 APC for ACM/SIG members and USD750 for non-members."

---

## 2. ACM Primary Article Template and `acmart`

### 2.1 Official ACM landing page

https://www.acm.org/publications/proceedings-template (page is behind Cloudflare for direct fetches; content retrieved 2026 and mirrors the text below).

Exact quotes:

> "acmart.cls, the official ACM Primary article template for LaTeX, consolidates 8 individual ACM journal and ACM proceedings templates. The [primary] template is available in the following formats*: (last update June 28, 2026)"

> "[LaTeX (Version 2.20)](https://portalparts.acm.org/hippo/latex_templates/acmart-primary.zip)"

> "Before using the ACM LaTeX article template, everyone should read the [TeX User Guide](https://portalparts.acm.org/hippo/latex_templates/acmart.pdf) which comprises the first section of the document; authors who plan to use their own packages should read the longer TeX Implementation Guide which follows."

> "To ensure 100% compatibility, please check the [approved list of LaTeX packages](https://www.acm.org/publications/taps/whitelist-of-latex-packages) to be used with the Primary Article Template before creating your document."

> "Fonts used in the template **cannot** be substituted; margin adjustments are not allowed."

> "**NOTE:** Conference proceedings must publish using either the ACM "sigconf" or "SIGPLAN" proceedings template. Most proceedings authors (including ICPS authors) will use the "sigconf" proceedings template. If you are unsure which template variant to use, please request clarification from your event or publication contact."

> "**NOTE:** Journal templates All journal use acmsmall with the following exceptions: acmlarge – Large single column format, used for DGOV, DTRAP, HEALTH, IMWUT, JOCCH, TAP; acmtog – Large double column format, used for TOG"

> "Document Last Revised: July 10, 2025 by Craig Rodkin and Bernadette Shade"

**Important conflict resolution:** the generic ACM NOTE says proceedings use `sigconf`, but FSE 2027 explicitly mandates `acmsmall`. This is correct and intentional: FSE Research Track papers are published in **PACMSE** (*Proceedings of the ACM on Software Engineering*), so the "conference published as an ACM journal" rule applies. Verified in `acmart.dtx`: PACMSE is an `acmsmall`-format journal (`\def\@journalName{Proceedings of the ACM on Software Engineering}`), and the docs state: "Sometimes conference proceedings are published as a special issue (or issues) of an ACM journal. In this case, you should use the journal format. The templates `sample-acmsmall-conf.tex` … show how to enter conference information." **Follow the FSE CFP, not the generic ACM NOTE.**

### 2.2 Current `acmart` version

| Field | Value |
|---|---|
| Version on CTAN | **2.20**, dated **2026-08-16** (per https://ctan.org/pkg/acmart) |
| Version shipped by ACM | "acmart class version 2.20 (August 18, 2026)" (ACM author page) |
| Development head on GitHub | **2.21, 2028-08-23** (development only — not for submission) |
| License | LPPL 1.3 |
| Maintainer | Boris Veytsman |
| CTAN package page | https://ctan.org/pkg/acmart |
| CTAN sources | https://ctan.org/tex-archive/macros/latex/contrib/acmart |
| ACM zip | https://portalparts.acm.org/hippo/latex_templates/acmart-primary.zip |
| GitHub (dev) | https://github.com/borisveytsman/acmart |
| User Guide PDF | https://portalparts.acm.org/hippo/latex_templates/acmart.pdf (also https://mirrors.ctan.org/macros/latex/contrib/acmart/acmart.pdf) |

Relevance note from the acmart changelog: **v2.20 (2026-08-16): "Conference proceedings in acmsmall now use conference headings."** — this is exactly the FSE use case.

### 2.3 Samples shipped with `acmart` (authoritative list)

The samples are generated from `samples.dtx` by `samples.ins`. The full list of generated `.tex` files (from https://raw.githubusercontent.com/borisveytsman/acmart/master/samples/samples.ins) is:

```
acmmanuscript.tex        acmsmall.tex             acmsmall-submission.tex
acmsmall-biblatex.tex    acmlarge.tex             acmtog.tex
sigconf.tex              sigconf-biblatex.tex     sigconf-authordraft.tex
sigconf-i13n.tex         sigconf-lualatex.tex     sigplan.tex
acmsmall-conf.tex        acmtog-conf.tex          acmcp.tex
acmengage.tex            acmsmall-tagged.tex      sigconf-tagged.tex
```

CTAN/ACM also ship the compiled PDFs (`acmsmall.pdf`, `sigconf.pdf`, `acmsmall-conf.pdf`, `acmsmall-submission.pdf`, `acmsmall-biblatex.pdf`, `acmsmall-tagged.pdf`, `acmtog.pdf`, `acmtog-conf.pdf`, `acmlarge.pdf`, `acmmanuscript.pdf`, `acmcp.pdf`, `acmengage.pdf`, `sigconf-*.pdf`, `sigplan.pdf`) — see https://ctan.org/tex-archive/macros/latex/contrib/acmart/samples (mirror: https://ctan.net/macros/latex/2e/contrib/acmart/samples/). Note the `sample-` prefix used in older releases and in prose: modern releases drop it.

Per the class's own sample descriptions (`acmart.dtx`):

- `acmmanuscript`: "A proceedings paper in the manuscript format."
- `acmsmall`: "A journal paper in the `acmsmall` format."
- `acmsmall-biblatex`: "A journal paper using experimental biblatex bibliography processing."
- `acmlarge`: "A journal paper in the `acmlarge` format."
- `acmtog`: "A journal paper in the `acmtog` format."
- `sigconf`: "A proceedings paper in the standard `sigconf` format."
- `sigconf-biblatex`: "A proceedings paper in the `sigconf` format using experimental biblatex bibliography processing."
- `sigconf-authordraft`: "…with the `authordraft` option selected."
- `sigconf-i13n`: "…with multilanguage titles and abstract."
- `sigconf-lualatex`: "A proceedings paper in the `sigconf` format, LuaLaTeX version."
- `sigplan`: "A proceedings paper in the `sigplan` format."
- `acmsmall-conf`: "A proceedings paper in the `acmsmall` format for the publication in a journal using this option."
- `acmtog-conf`: "A proceedings paper in the `acmtog` format for the publication in a journal using this option."
- `acmcp`: "A sample of ACM Cover Page used by JDS."
- `acmengage`: "A sample of ACM Engage publication."
- `acmsmall-tagged` / `sigconf-tagged`: tagged-PDF (accessibility) variants; per `acmart.dtx`, "You must use `lualatex` to make the document fully tagged. For some features you may need `lualatex-dev`."

**Which sample corresponds to our option line?**

| Option line | Matching sample | Notes |
|---|---|---|
| `\documentclass[acmsmall,screen,review,anonymous]{acmart}` | **`acmsmall-submission.tex`** — its source is literally `\documentclass[acmsmall,screen,anonymous,review]{acmart}` | Exact match to FSE's requested option set. |
| `\documentclass[acmsmall]{acmart}` (plain journal demo) | `acmsmall.tex` | Baseline journal layout, no review/anonymity options. |
| Conference-in-a-journal (bibstrip shows conference header, no journal name) | **`acmsmall-conf.tex`** — the file FSE names as "sample-acmsmall-conf.tex" | This is the file that demonstrates `\acmConference{...}` inside the `acmsmall` journal format, which is how FSE/PACMSE proceedings are laid out. |
| `\documentclass[sigconf]{acmart}` | `sigconf.tex` | Standard two-column ACM proceedings — **not** what FSE wants. |

Recommended combination for FSE 2027: start from `acmsmall-conf.tex` (conference metadata in bibstrip, which FSE's CFP explicitly names and which acmart 2.20 introduces as "conference headings"), and apply the FSE option line `[acmsmall,screen,review,anonymous]` from `acmsmall-submission.tex`. Then, for camera-ready/TAPS, drop `review`/`anonymous` and fill in the rights-form commands.

### 2.4 What each sample demonstrates (key differences)

- `acmsmall` vs `sigconf`: `acmsmall` = single-column journal/`acmsmall` layout (FSE's mandated "single-column page layout"); `sigconf` = two-column proceedings.
- `acmsmall-submission` = the anonymous-review variant of `acmsmall`.
- `acmsmall-conf` = `acmsmall` layout but with `\acmConference{}{}{}` driving the header/bibstrip instead of `\acmJournal{...}`.
- `*-biblatex` = Biblatex + `biber` (styles `acmnumeric`/`acmauthoryear`, `\printbibliography`).
- `*-lualatex` = Unicode-engine build.
- `*-tagged` = tagged-PDF/accessibility build requiring `lualatex`/`lualatex-dev`.
- `*-i13n` = multi-language titles/abstracts/keywords.

---

## 3. TeX engine and recommended build order

### 3.1 Does FSE 2027 require `pdflatex` or allow `xelatex`?

**FSE 2027's CFP does not name a TeX engine.** It specifies only the class, options, page limits, page layout and citation formats. **"Unverified"** — no FSE 2027 statement about `pdflatex` vs `xelatex` vs `lualatex` exists on the CFP or dates pages.

What *is* verifiable:

1. **ACM's official recommendation (2026): LuaLaTeX.** From https://authors.acm.org/proceedings/production-information/preparing-your-article-with-latex:
   > "**Please note, we recommend using LuaLaTeX compiler with texlive version 2025 onwards, for preparing your LaTeX article. This will help us in implementing a workflow that produces accessible PDFs, by default.**"
   and "**We also recommend using the LuaLaTeX compiler with Overleaf.**"
   (The page also states: "Authors who use LaTeX to prepare their articles can obtain the 'acmart' class version 2.20 (August 18, 2026)".)

2. **`acmart` itself supports pdfLaTeX, XeLaTeX and LuaLaTeX.** The class branches on the engine and ships different font setups (`acmart.dtx`): `\ifxetex` and `\ifluatex` both load `unicode-math` + `LibertinusMath-Regular.otf` + `libertine` + `inconsolata`; the `\ifPDFTeX` branch loads `glyphtounicode`, `cmap`, `fontenc[T1]`, `libertine` (Type1), `zi4`, `newtxmath`. A dedicated `sigconf-lualatex.tex` sample exists.

3. **acmart's own sample build defaults to `pdflatex`.** The official `samples/Makefile` (https://raw.githubusercontent.com/borisveytsman/acmart/master/samples/Makefile) sets `ENGINE = pdflatex` and `BIBENGINE = bibtex`, overriding only for `sigconf-lualatex` (`ENGINE = lualatex`) and the tagged samples (`ENGINE = lualatex-dev`).

**Bottom line:** for review submission, `pdflatex` is safe and is the acmart default; `xelatex` and `lualatex` are supported by the class and are not prohibited by FSE; ACM now *recommends* LuaLaTeX for production/accessibility. If you use `xelatex`/`lualatex`, keep `\documentclass` options unchanged and do not load packages outside ACM's approved list.

### 3.2 Recommended build order

**acmart's official sample workflow (BibTeX + `ACM-Reference-Format`), verbatim from `samples/Makefile`:**

```
%.pdf: %.tex acmart.cls ACM-Reference-Format.bst
	${ENGINE} $*
	- ${BIBENGINE} $*
	${ENGINE} $*
	while ( grep -q 'Warning: .* may have changed' $*.log) \
	  do ${ENGINE} $*; done
```
with `ENGINE = pdflatex`, `BIBENGINE = bibtex`. I.e. **pdflatex → bibtex → pdflatex → repeat pdflatex until no "may have changed" warnings** (this reproduces the classic `pdflatex / bibtex / pdflatex / pdflatex` order).

**ACM's official BibTeX setup, verbatim:**

> "The bibliography style and BibTeX file are identified with these two commands, placed after the last section or the Acknowledgments, and before any appendices:"
```
\bibliographystyle{ACM-Reference-Format}
\bibliography{name-of-the-bibtex-file}
```
> "Please use BibTeX to prepare your references, and as with the authors of your article, please use authors' full names in the references."

And from `acmart.dtx` §Bibliography:

> "This uses the `natbib` package for formatting references and the BibTeX style file `ACM-Reference-Format.bst` for BibTeX processing. You can disable loading of `natbib` using the option `natbib=false` in `\documentclass`. However, it is not recommended, as well as the use of BibTeX styles other than `ACM-Reference-Format.bst`, and may delay the processing of the manuscript."

**BibLaTeX alternative (not recommended for FSE):** `acmart.dtx` ships `acmnumeric`/`acmauthoryear` Biblatex styles (use with `natbib=false`, `\addbibresource{}`, `\printbibliography`, backend `biber`), but warns: "This support is highly experimental and currently is *not* supported by TAPS!"

**Citation style:** FSE 2027 — "Papers may use either numeric or author-year format for citations." ACM default is numeric; `\citestyle{acmauthoryear}` (in preamble) switches to author-year. ACM: "The default citation and reference format for ACM publications is the 'numbered' format. Articles presented at conferences sponsored by ACM SIGGRAPH and ACM SIGPLAN use the 'author year' format."

### 3.3 Other hard formatting constraints worth knowing (ACM, verbatim)

- "Modifying the template — including but not limited to: adjusting margins, typeface sizes, line spacing, paragraph and list definitions, and the use of the `\vspace` command to manually adjust the vertical spacing between elements of your work — is not allowed." / "Your document will be returned to you for revision if modifications are discovered."
- "The 'acmart' document class requires the use of the 'Libertine' typeface family. … The 'lmodern' and 'ltimes' packages should not be used."
- "CCS concepts and user-defined keywords are required for all articles over two pages in length."
- Acknowledgements must use `\begin{acks}…\end{acks}` (not `\section`), placed before references.
- Appendices: `\appendix` after the bibliography.
- "The 'ACM Reference Format' text is required for all articles over one page in length."
- Package whitelist: https://authors.acm.org/proceedings/production-information/accepted-latex-packages — "If your article is prepared with a LaTeX package that is not on this list, it will be returned for correction." Do not load packages already inside `acmart` (`amsmath, array, booktabs, caption, fancyvrb, graphicx, hypdoc, libertine, longtable, newtxmath, tabularx, zi4`, and also `geometry, hyperref, natbib, microtype, …`).
- "Authors should also refrain from defining their own LaTeX commands with the `\newcommand` command, as these will also generate a validation error." (ACM TAPS guidance; note this is a production-stage constraint.)
- Every figure/table should carry `\Description{...}` alt text.

---

## 4. Recent (2024–2026) FSE / ICSE / ASE / TOSEM papers: `acmart` + theory/formal model + experimental evaluation

Criteria: (a) formatted with `acmart` using `acmsmall` or `sigconf`; (b) an empirical SE paper with **both** a theory/formal-model (or formal problem-formulation) section **and** an experimental evaluation.

**Two important venue findings first:**

1. **ASE is not usable for criterion (a).** ASE proceedings are published by IEEE; the ASE 2025 papers checked compile with `\documentclass[10pt,conference]{IEEEtran}`, not `acmart`. No ASE 2025 paper satisfies (a).
2. **FSE research papers are now `acmsmall` (PACMSE), not `sigconf`.** FSE 2026 papers appear in *Proceedings of the ACM on Software Engineering* (PACMSE) and declare `\acmJournal{PACMSE}` with the `acmsmall` option. Only the older FSE 2025 conference-volume tracks (DOI prefix `10.1145/3696630`) map to `sigconf`. **ICSE 2026 is `sigconf`** (DOI prefix `10.1145/3744916`).

Metadata below was cross-checked against the OpenAlex API; the `acmart` option claims marked **[source-verified]** were read from the literal `\documentclass` line in the paper's downloaded LaTeX source. Papers 1, 2, 5, 6 were additionally re-verified for this report by downloading `https://arxiv.org/e-print/<id>` and grepping the sources. Priority is given to PACMSE (FSE) and TOSEM, and a public LaTeX source is flagged for every paper where one exists.

### 4.1 Event-B Agent: Towards LLM Agent for Formal Model Synthesis and Repair — **best format match (same FSE/acmsmall line)**

- **Authors:** Hongshu Wang; Xinyue Zuo; Yuhan Sun; Qin Li; Yamine Ait Ameur; Jin Song Dong
- **Year / venue:** 2026, FSE 2026 Research Track, published in PACMSE vol. 3, issue FSE, pp. 4804–4826
- **DOI:** https://doi.org/10.1145/3808218
- **`acmart` option:** `acmsmall` — **[source-verified]**: literal line `\documentclass[acmsmall]{acmart}`
- **Public LaTeX source:** YES — `https://arxiv.org/e-print/2605.17475` (arXiv abs: https://arxiv.org/abs/2605.17475)
- **Code / replication:** https://github.com/HongshuW/EventB_Agent ; Zenodo https://doi.org/10.5281/zenodo.19642103
- **Theory + empirics:** `Preliminary` fixes Event-B formal semantics, refinement obligations and proof-rule grammar; `Methodology` formalises refinement-strategy planning and model/proof repair; `Evaluation` runs RQ1–RQ4 (performance, ablation, efficiency, qualitative) over 27 formal systems.

### 4.2 Fault-Tolerant Design and Multi-Objective Model Checking for Real-Time Deep Reinforcement Learning Systems — TOSEM 2026

- **Authors:** Guoxin Su; Thomas J. Robinson; Hoa Khanh Dam; Li Liu; David S. Rosenblum
- **Year / venue:** 2026, TOSEM (vol./pages not yet assigned in the indexed record)
- **DOI:** https://doi.org/10.1145/3809499
- **`acmart` option:** `acmsmall` — **[source-verified]**: literal line `\documentclass[acmsmall,screen]{acmart}`
- **Public LaTeX source:** YES — `https://arxiv.org/e-print/2603.23113` (abs: https://arxiv.org/abs/2603.23113)
- **Code / replication:** https://github.com/gxshub/mopmc and https://github.com/gxshub/realtime-drl-switch
- **Theory + empirics:** a *Formal Design Framework* (timed automata → MDP switch model) plus *Convex Query on Multi-Objective MDP* (convex query, policy-value iteration, random scheduler) with an end-of-paper *Formal Proofs* appendix; evaluated on an autonomous-driving case study plus MOPMC runtime performance.

### 4.3 System Safety Monitoring of Learned Components Using Temporal Metric Forecasting — TOSEM 2025

- **Authors:** Sepehr Sharifi; Andrea Stocco; Lionel C. Briand
- **Year / venue:** 2025, TOSEM vol. 34, no. 6, pp. 1–43
- **DOI:** https://doi.org/10.1145/3712196 ; preprint https://arxiv.org/abs/2405.13254
- **`acmart` option:** `acmsmall` — **[source-verified]**: literal line `\documentclass[acmsmall, screen]{acmart}`
- **Public LaTeX source:** YES — `https://arxiv.org/e-print/2405.13254`
- **Replication package:** https://figshare.com/articles/journal_contribution/SMForecaster_Replication_Package/25868947
- **Theory + empirics:** `Problem and Challenges` has a literal `Problem Definition` subsection formalising safety-metric forecasting; the solution section formalises probabilistic time-series forecasting; `Empirical Evaluation` compares four DL probabilistic forecasters on aviation + driving case studies (RQ1–RQ4: accuracy, violation prediction, sensitivity, latency/memory). Includes `Threats to Validity` and `Data Availability`.

### 4.4 SWE-Debate: Competitive Multi-Agent Debate for Software Issue Resolution — ICSE 2026

- **Authors:** Han Li; Yuling Shi; Shaoxin Lin; Xiaodong Gu; Heng Lian; Xin Wang; Yantao Jia; Tao Huang; Qianxiang Wang (OpenAlex mis-renders authors 1–2; the arXiv LaTeX source is authoritative)
- **Year / venue:** 2026, ICSE 2026, pp. 1380–1392
- **DOI:** https://doi.org/10.1145/3744916.3787810 ; preprint https://arxiv.org/abs/2507.23348
- **`acmart` option:** `sigconf` — **[source-verified]**: literal line `\documentclass[sigconf]{acmart}` (the source also contains a commented `\documentclass[sigconf,review,anonymous]{acmart}` for review)
- **Public LaTeX source:** YES — `https://arxiv.org/e-print/2507.23348`
- **Code / data:** https://github.com/YerbaPage/SWE-Debate
- **Theory + empirics:** `Methodology` opens with a literal `Problem Formulation` subsection formalising issue resolution over a code dependency graph `G=(V,E)` with localization chains and MCTS/UCT; `Multi-Agent Debate` formalises competitive ranking/refinement; `Results` reports RQ1–RQ4 + ablation + case study on SWE-bench. Directly relevant to a multi-agent mechanism paper.

### 4.5 A Formal Explainer for Just-In-Time Defect Predictions (FoX) — TOSEM 2024

- **Authors:** Jinqiang Yu; Michael Fu; Alexey Ignatiev; Chakkrit Tantithamthavorn; Peter J. Stuckey
- **Year / venue:** 2024, TOSEM vol. 33, no. 7, pp. 1–31
- **DOI:** https://doi.org/10.1145/3664809
- **`acmart` option:** **unverified** (TOSEM is an `acmsmall` journal and the author PDF is single-column, but no source was obtained to confirm the literal line)
- **Public LaTeX source:** not found (author PDF: https://people.eng.unimelb.edu.au/pstuckey/papers/TOSEM.pdf)
- **Code / replication:** https://github.com/trustablefox/exp_replication ; tool https://github.com/trustablefox/foxplainer
- **Theory + empirics:** `Preliminaries` defines formal (abductive) explanations and propositional satisfiability; FoX proves explanations provably correct and minimal; `Experimental Design`, `Experimental Results`, and a 54-practitioner user study.

### 4.6 The IDEA of Us: An Identity-Aware Architecture for Autonomous Systems — TOSEM 2024 — *game theory*

- **Authors:** Carlos Gavidia-Calderon; Anastasia Kordoni; Amel Bennaceur; Mark Levine; Bashar Nuseibeh
- **Year / venue:** 2024, TOSEM vol. 33, no. 6, article 164, pp. 1–38
- **DOI:** https://doi.org/10.1145/3654439 (open access, CC-BY)
- **`acmart` option:** **unverified** (TOSEM → `acmsmall` expected; author PDF is single-column ACM journal layout)
- **Public LaTeX source:** not found (accepted PDF: https://eprints.lancs.ac.uk/id/eprint/219502/4/TOSEM_accepted.pdf)
- **Code / replication:** https://github.com/cptanalatriste/wdywfm-adaptive-robot and the associated robot-assisted-evacuation repository
- **Theory + empirics:** `Preliminaries` includes a `Game Theory` subsection and `Modelling Cooperation` builds game-theoretic models of human–autonomous-system interaction, selecting strategies from equilibrium analysis; `Evaluation`/`Results` run a validated agent-based search-and-rescue simulation (13.6% median evacuation-time reduction). Strongest *game-theory* topic fit.

### 4.7 Technical Debt Monitoring Decision Making with Skin in the Game — TOSEM 2024 — *economic/evolutionary game modelling*

- **Authors:** Suwichak Fungprasertkul; Rami Bahsoon; Rick Kazman
- **Year / venue:** 2024, TOSEM vol. 33, no. 7, article 168, pp. 1–27
- **DOI:** https://doi.org/10.1145/3664805 (open access, CC BY)
- **`acmart` option:** **unverified** (TOSEM → `acmsmall`; ACM DL PDF returned HTTP 403, no source obtained)
- **Public LaTeX source:** not found
- **Code / replication:** https://github.com/TDMwSKN/TDMwSKNrepo
- **Theory + empirics:** the method "leverages Replicator Dynamics and Behavioural Learning" — an evolutionary-game model of asymmetric information and asymmetric payoffs — evaluated on two public industrial projects with Mann–Whitney U tests vs. a baseline.
- **Note:** also the closest *structural* analogue; see §5.

### 4.8 Cross-cutting observations from the survey

- **Public LaTeX sources are commonly available on arXiv** via `https://arxiv.org/e-print/<id>` (a `.tar.gz` of the actual sources, including `\documentclass[…]{acmart}`). This is the fastest way to copy the exact formatting conventions of an FSE/PACMSE paper.
- `dl.acm.org` returns HTTP 403 (Cloudflare) to automated fetches; DBLP is bot-walled; the Semantic Scholar API rate-limits. Workable sources: **OpenAlex API** (`https://api.openalex.org/works/https://doi.org/<doi>`) for metadata, **arXiv** for sources, and `r.jina.ai` as a text proxy for ACM DL full-text HTML.
- **Near-misses deliberately excluded** (so they are not re-hunted): TraceCoder (ICSE 2026, `sigconf`, DOI 10.1145/3744916.3773187) — multi-agent but no theory section; ProxyWar (ICSE 2026, `sigconf`, DOI 10.1145/3744916.3773220) — benchmark/tournament, no formal-model section; "Introducing Repository Stability" (FSE 2025, DOI 10.1145/3696630.3728498) — mathematical criteria but explicitly no experiments yet; "Reimagining Peer Review Process Through Multi-Agent Mechanism Design" (ICSE-FoSE 2026, DOI 10.1145/3793657.3793893) — mechanism design but a 4-page position paper; "Boosting Gas Revenues of Ethereum Miners" (ICSE 2026, DOI 10.1145/3744916.3787770) — combinatorial-optimisation formulation suggested by the abstract, sections **unverified** (DL blocked).

---

## 5. Exemplary papers whose section structure is closest to our target

Target structure: Introduction; Background and Related Work; Problem Formulation; Mechanism; Analysis/Theory; Experimental Methodology; Results; Threats to Validity; Conclusion; Data Availability.

Headings below were transcribed from fetched full text / downloaded LaTeX sources. **Bold markers** flag sections that match a target slot.

### 5.1 Exemplar A — Event-B Agent (FSE 2026 / PACMSE) — **closest same-venue, same-format analogue**

Headings in document order (verified from `\input` order in `main.tex`):

```
1  Introduction                              [= Introduction]
2  Motivation
     2.1 Motivating Example
     2.2 Problem Statement                   [≈ Problem Formulation]
3  Preliminary                               [≈ Background]
4  Methodology                               [= Mechanism]
     4.1 Overview
     4.2 Refinement Strategy Planning
     4.3 Model Synthesis
     4.4 Model & Proof Repair
5  Evaluation                                [= Experimental Methodology + Results]
     5.1 Experimental Setting
     5.2 RQ1. Overall Performance
     5.3 RQ2. Ablation Study
     5.4 RQ3. Efficiency
     5.5 RQ4. How does Event-B Agent construct and repair models?
6  Related Work                              [≈ Background and Related Work]
7  Threats to Validity                       [= Threats to Validity]
8  Conclusion                                [= Conclusion]
9  Data Availability                         [= Data Availability]
```

- **Why closest:** identical venue family and identical `acmsmall` format; it is the only exemplar that reproduces the target's **tail exactly** — `Threats to Validity` → `Conclusion` → `Data Availability` as three top-level sections, with `Data Availability` as its own numbered `\section` after the Conclusion.
- **Deviations:** no separate `Analysis/Theory` section (formal semantics live in `Preliminary` and the proofs are folded into `Methodology`/`Evaluation`); `Related Work` comes **after** the evaluation rather than merged with `Background`; no single top-level `Results` (RQ subsections live under `Evaluation`); the problem formulation is a *subsection* (`2.2 Problem Statement`).
- **Data Availability:** YES, top-level, after Conclusion.
- **Sources:** https://arxiv.org/abs/2605.17475 ; LaTeX source `https://arxiv.org/e-print/2605.17475` ; https://doi.org/10.1145/3808218

### 5.2 Exemplar B — "Technical Debt Monitoring Decision Making with Skin in the Game" (TOSEM 2024) — **closest intellectual spine**

Headings in order (transcribed from the ACM DL full text via the `r.jina.ai` proxy):

```
1  Introduction
2  Background: Skin in the Game
3  Approach to Skin in the Game in Technical Debt Management Decision Making
     3.1 Asymmetries in TDM Decision-Making         [≈ Problem Formulation]
     3.2 Guideline for Managing TD Decisions with Skin in the Game
4  Applying and Formalising Skin in the Game Thinking in Technical Debt Monitoring   [= Mechanism + Analysis/Theory]
     4.1 Three Steps Method for Applying Skin in the Game Thinking to TD Monitoring
          4.1.1 Weighting in TD Monitoring.
          4.1.2 Limited Actions from TD Monitoring Result.
     4.2 Weighting of Monitored TD
     4.3 Automated Monitoring Corrective Actions
5  Case Studies                                [= Experimental Methodology]
     5.1 Case A: Apache Accumulo
     5.2 Case B: Apache Cocoon
6  Evaluation
     6.1 Evaluation Setting
7  Result and Discussions                       [= Results]
     7.1 Research Question 1
     7.2 Research Question 2
     7.3 Research Question 3
     7.4 Research Question 4
8  Threat to Validity                           [= Threats to Validity]
9  Related Work
10 Conclusion and Discussions                   [= Conclusion]
   References
```

- **Why closest:** the only candidate reproducing the target's full intellectual spine — background → problem formulation via asymmetries → a mechanism explicitly "Applying and Formalising" the model (Replicator Dynamics / Nash analysis) → separate Case Studies + Evaluation → Results → Threats → Conclusion — and it is an *economic/game-theoretic* SE paper, exactly the target genre.
- **Deviations:** no literal `Mechanism` or `Analysis/Theory` headings; `Threat` is singular; `Related Work` is at the **end**; no `Data Availability` section (repository linked inline: https://github.com/TDMwSKN/TDMwSKNrepo).
- **Data Availability:** NO.
- **Sources:** https://doi.org/10.1145/3664805 ; https://r.jina.ai/https://dl.acm.org/doi/10.1145/3664805

### 5.3 Exemplar C — "System Safety Monitoring of Learned Components Using Temporal Metric Forecasting" (TOSEM 2025) — **closest literal "Problem Definition" + mechanism + Data Availability**

Headings in document order (verified from `\input` order in `preamble.tex`):

```
1  Introduction                                [= Introduction]
2  Background                                  [≈ Background]
3  Problem and Challenges                      [= Problem Formulation]
     3.1 Problem Definition
     3.2 Challenges
4  Related Work                                [≈ Background and Related Work]
5  Temporal Forecasting of Safety Metrics      [= Mechanism]
6  Empirical Evaluation                        [= Experimental Methodology + Results]
     6.1 Evaluation Subjects
     6.2 Models Under Evaluation
     6.3 RQ1: Safety Metric Forecast Accuracy
     6.4 RQ2: Safety Violation Prediction Accuracy
     6.5 RQ3: Prediction Accuracy Sensitivity Analysis
     6.6 RQ4: Latency and Memory Overhead
     6.7 Discussion
     6.8 Threats to Validity                   [= Threats to Validity]
     6.9 Data Availability                     [= Data Availability]
7  Conclusion and Future Work                  [= Conclusion]
```

- **Why useful:** it is the cleanest modern example of the `Problem Definition` → mechanism → RQ-structured evaluation → `Threats to Validity` → `Data Availability` chain, all inside `acmsmall`.
- **Deviations:** `Data Availability` is a **subsection at the end of the Evaluation, placed *before* the Conclusion** — the opposite of FSE 2027's mandated "after the Conclusion"; there is no separate `Analysis/Theory` section; `Results` is not a top-level section.
- **Data Availability:** YES, but in the wrong position for FSE 2027 — do **not** copy this placement.
- **Sources:** https://arxiv.org/abs/2405.13254 ; LaTeX source `https://arxiv.org/e-print/2405.13254` ; https://doi.org/10.1145/3712196

### 5.4 Exemplar D — "SWE-Debate" (ICSE 2026) — **closest literal "Problem Formulation" subsection + multi-agent mechanism**

Headings in order (verified from the downloaded LaTeX source):

```
1  Introduction
2  Motivation
3  Methodology                                 [= Mechanism]
     3.1 Problem Formulation                   [= Problem Formulation]
     3.2 Fault Propagation Traces Proposal
     3.3 Multi-Agent Debate
     3.4 Patch Generation
4  Experimental Setup                          [= Experimental Methodology]
     4.1 Research Questions
     4.2 Datasets
     4.3 Baselines
     4.4 Metrics
     4.5 Implementation Details
5  Results                                     [= Results]
     5.1 RQ1: Effectiveness on Issue Resolution
     5.2 RQ2: Ablation Study
     5.3 RQ3: Localization Performance Comparison
     5.4 RQ4: Impact of the Chain Depth.
     5.5 Case Study
6  Discussion
     6.1 Strengths
     6.2 Limitations and Future Work
7  Threats to Validity                         [= Threats to Validity]
8  Related Work
9  Conclusion
   (appendices: SWE-Bench-Verified-S; Hyperparameters of MCTS; Prompt Templates)
```

- **Why useful:** closest match for a multi-agent mechanism paper with an explicit `Problem Formulation` subsection — but note it uses `sigconf` (two-column), **not** the FSE-mandated `acmsmall`.
- **Deviations:** `sigconf` not `acmsmall`; no `Data Availability` section; `Related Work` near the end.
- **Data Availability:** NO.
- **Sources:** https://arxiv.org/abs/2507.23348 ; LaTeX source `https://arxiv.org/e-print/2507.23348` ; https://doi.org/10.1145/3744916.3787810

### 5.5 Bonus reference for the exact tail — "Software Fairness Dilemma: Is Bias Mitigation a Zero-Sum Game?" (FSE 2025 / PACMSE)

Headings in order as published: `1 Introduction`; `2 Preliminaries` (2.1 ML Software Fairness; 2.2 Relevance of Bias Mitigation to SE; **2.3 Related Work**); `3 Experimental Setup` (3.1 Research Questions; 3.2 Bias Mitigation Methods; 3.3 Bias Mitigation Tasks; 3.4 Evaluation Metrics; 3.5 Implementation Details); `4 RQ1…`; `5 RQ2…`; `6 RQ3…`; `7 RQ4…`; `8 Discussion` (8.1 Comparison With Previous Work; 8.2 Qualitative Insights; 8.3 Implications; **8.4 Threats to Validity**); `9 Conclusion`; **`10 Data Availability`**; `11 Acknowledgments`; `References`. DOI https://doi.org/10.1145/3729350. This paper is the exact published template for FSE's `Conclusion` → `Data Availability` tail (though it is an empirical study with no formal-mechanism section, and its `Threats to Validity` is a Discussion subsection).

### 5.6 Section-by-section mapping to the target

| Target heading | Best exemplar to copy |
|---|---|
| Introduction | any; A/D |
| Background and Related Work | **A** (separate Motivation + Preliminary + Related Work; RW after Evaluation) or C (Background + Related Work) |
| Problem Formulation | **C** (`3 Problem and Challenges` / `3.1 Problem Definition`) or **D** (`3.1 Problem Formulation`) |
| Mechanism | **B** (`4 Applying and Formalising…`) or **A** (`4 Methodology`) |
| Analysis/Theory | **B** (Replicator Dynamics / Nash inside §3–§4) — *no exemplar has a standalone Analysis section; expect to place theory inside the Mechanism section like B, or as a `Preliminary`/formal appendix like A* |
| Experimental Methodology | **D** (`4 Experimental Setup`) or **C** (`6.1 Evaluation Subjects`, `6.2 Models`) |
| Results | **D** (`5 Results` with RQ subsections) |
| Threats to Validity | **A** (`7 Threats to Validity`) or **D** (`7 Threats to Validity`) |
| Conclusion | **A** (`8 Conclusion`), then Data Availability |
| Data Availability | **A** (`9 Data Availability`, top-level, after Conclusion) and the FSE 2025 paper `10 Data Availability` — this is the FSE-mandated placement; **do not** copy C's pre-Conclusion subsection |

**Ranking summary.** (1) *Event-B Agent* (FSE 2026/PACMSE) is the closest **format and tail** analogue — same `acmsmall` option line and the exact `Threats to Validity` → `Conclusion` → `Data Availability` order. (2) *Technical Debt with Skin in the Game* (TOSEM 2024) is the closest **intellectual** analogue — game-theoretic/economic model + mechanism + evaluation, but Related Work sits last and there is no Data Availability section. (3) *SMForecaster* (TOSEM 2025) is the closest **Problem Definition → mechanism → evaluation** analogue, with a Data Availability section misplaced before the Conclusion. (4) *SWE-Debate* (ICSE 2026) is the closest **multi-agent + Problem Formulation** analogue but is `sigconf`, not `acmsmall`.

---

## Source URL index

- https://conf.researchr.org/track/fse-2027/fse-2027-papers
- https://conf.researchr.org/dates/fse-2027
- https://conf.researchr.org/home/fse-2027
- https://fse2027.hotcrp.com/
- https://www.acm.org/publications/proceedings-template
- https://authors.acm.org/proceedings/production-information/preparing-your-article-with-latex
- https://authors.acm.org/proceedings/production-information/accepted-latex-packages
- https://www.acm.org/publications/authors/bibtex-formatting
- https://ctan.org/pkg/acmart
- https://ctan.org/tex-archive/macros/latex/contrib/acmart
- https://ctan.org/tex-archive/macros/latex/contrib/acmart/samples
- https://ctan.net/macros/latex/2e/contrib/acmart/samples/
- https://github.com/borisveytsman/acmart
- https://raw.githubusercontent.com/borisveytsman/acmart/master/README
- https://raw.githubusercontent.com/borisveytsman/acmart/master/acmart.dtx
- https://raw.githubusercontent.com/borisveytsman/acmart/master/samples/samples.dtx
- https://raw.githubusercontent.com/borisveytsman/acmart/master/samples/samples.ins
- https://raw.githubusercontent.com/borisveytsman/acmart/master/samples/Makefile
- https://portalparts.acm.org/hippo/latex_templates/acmart-primary.zip
- https://portalparts.acm.org/hippo/latex_templates/acmart.pdf

### Papers surveyed in §4–§5 (metadata verified via OpenAlex; sources via arXiv `e-print`)

- Event-B Agent (FSE 2026 / PACMSE) — https://doi.org/10.1145/3808218 · https://arxiv.org/abs/2605.17475 · https://arxiv.org/e-print/2605.17475 · https://github.com/HongshuW/EventB_Agent · https://doi.org/10.5281/zenodo.19642103
- Fault-Tolerant Design & Multi-Objective Model Checking for Real-Time DRL (TOSEM 2026) — https://doi.org/10.1145/3809499 · https://arxiv.org/abs/2603.23113 · https://arxiv.org/e-print/2603.23113 · https://github.com/gxshub/mopmc · https://github.com/gxshub/realtime-drl-switch
- System Safety Monitoring of Learned Components Using Temporal Metric Forecasting (TOSEM 2025) — https://doi.org/10.1145/3712196 · https://arxiv.org/abs/2405.13254 · https://arxiv.org/e-print/2405.13254 · https://figshare.com/articles/journal_contribution/SMForecaster_Replication_Package/25868947
- SWE-Debate (ICSE 2026) — https://doi.org/10.1145/3744916.3787810 · https://arxiv.org/abs/2507.23348 · https://arxiv.org/e-print/2507.23348 · https://github.com/YerbaPage/SWE-Debate
- A Formal Explainer for Just-In-Time Defect Predictions (TOSEM 2024) — https://doi.org/10.1145/3664809 · https://people.eng.unimelb.edu.au/pstuckey/papers/TOSEM.pdf · https://github.com/trustablefox/exp_replication
- The IDEA of Us (TOSEM 2024) — https://doi.org/10.1145/3654439 · https://eprints.lancs.ac.uk/id/eprint/219502/4/TOSEM_accepted.pdf
- Technical Debt Monitoring Decision Making with Skin in the Game (TOSEM 2024) — https://doi.org/10.1145/3664805 · https://github.com/TDMwSKN/TDMwSKNrepo
- Software Fairness Dilemma: Is Bias Mitigation a Zero-Sum Game? (FSE 2025 / PACMSE) — https://doi.org/10.1145/3729350
- Metadata helper used throughout: `https://api.openalex.org/works/https://doi.org/<DOI>`
