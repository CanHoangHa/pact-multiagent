# Related-work and format source pool (for `manuscript/main.tex`)

> Status: external research notes. **Not** a bibliography. Nothing here may enter
> `manuscript/references.bib` until `manuscript/reference-audit.md` records a
> primary-source check, per the rule in that file and in
> `manuscript/plans/2026-09-19-runtime-v5-manuscript.md`.
> Compiled 2026-09-19. Every entry below is marked verified or unverified.

## Why this file exists

The current manuscript has three bibliography entries
(`rosenthal1973`, `monderer1996`, `beller2017`). The 24 August 2026 proposal PDFs in
`docs/proposal/` reference a 57-entry bibliography that is described as "all verified" but
which does not exist anywhere in the working tree. The 57 entries are recoverable only from
the rendered bibliography of `docs/proposal/main.pdf`. This file records that pool plus
newer work found afterwards, so the entries can be re-verified instead of re-discovered.

`manuscript/references.bib` is currently untracked (`git ls-files manuscript/` lists only
`README.md` and the `.gitkeep` files), so no version of the larger bibliography exists in git
history either.

---

## Part 1 — Format: what "same format" means for this paper

Verified from the FSE 2027 Research Track CFP
(<https://conf.researchr.org/track/fse-2027/fse-2027-papers>), fetched 2026-09-19.

The option line in `main.tex` line 1 is exactly what the CFP requires:

```
\documentclass[acmsmall,screen,review,anonymous]{acmart}
```

| Constraint | Value (verbatim from CFP) |
| --- | --- |
| Page limit | "no more than 18 pages for all text and figures, plus 4 pages for references" |
| Major revision | "no more than 20 pages for all text and figures, plus 4 pages for references" |
| Template | `sample-acmsmall-conf.tex` from the `acmart` samples folder, with the `acmsmall` option |
| Layout | "It is a single-column page layout." |
| Citations | "Papers may use either numeric or author-year format" |
| Non-compliance | "Submissions that do not comply with the above instructions will be desk rejected without review." |
| Review model | Double-anonymous, "heavy" |
| Required section | A statement "in a section named Data Availability after the Conclusion section"; it "will not count towards the page limit" |
| Deadline | Full paper Fri 2 Oct 2026, AoE (UTC-12h) |

Do **not** switch to `sigconf`. ACM's generic template page says conference proceedings use
`sigconf`, but FSE Research Track papers appear in PACMSE, which is an `acmsmall`-format
journal. The FSE CFP overrides the generic note.

### Where to get the template

| Source | URL |
| --- | --- |
| ACM ready-made zip | <https://portalparts.acm.org/hippo/latex_templates/acmart-primary.zip> |
| CTAN package | <https://ctan.org/pkg/acmart> |
| CTAN samples (compiled PDFs) | <https://ctan.org/tex-archive/macros/latex/contrib/acmart/samples> |
| GitHub (development) | <https://github.com/borisveytsman/acmart> |
| Debian/Ubuntu package | `texlive-publishers` (provides `acmart.cls` + `ACM-Reference-Format.bst`) |

`acmart` version at time of writing: **2.20, 2026-08-16**. The v2.20 changelog entry
"Conference proceedings in `acmsmall` now use conference headings" is exactly the FSE case.
The version installed locally via `texlive-publishers` (2023.20240207-1) is **2.03,
2024/02/04** — i.e. older. It builds without error today, but it predates the acmsmall
conference-headings change, so install current `acmart` from CTAN or the ACM zip before the
camera-ready build rather than relying on the Debian package.

Samples are generated from `samples.dtx` by `samples.ins`; the generated names are
`acmsmall.tex`, `acmsmall-conf.tex`, `acmsmall-submission.tex`, `sigconf.tex`, etc.
Note the naming discrepancy: the CFP says `sample-acmsmall-conf.tex` (older `sample-` prefix)
while current releases generate `acmsmall-conf.tex`. Same file.

For our option set the closest sample is `acmsmall-submission.tex`, whose source literally
reads `\documentclass[acmsmall,screen,anonymous,review]{acmart}`.

### Engine and build order

FSE 2027 does not name an engine. ACM currently *recommends* LuaLaTeX for production
accessibility; `acmart`'s own `samples/Makefile` defaults to `ENGINE = pdflatex`,
`BIBENGINE = bibtex`. So `pdflatex` is safe for review; `xelatex` and `lualatex` are
supported and not prohibited.

Build order, from the acmart `samples/Makefile`:

```
pdflatex -> bibtex -> pdflatex -> repeat pdflatex while the log says
"Warning: ... may have changed"
```

**Verified working build.** `manuscript/main.pdf` exists (6 pages, 0 LaTeX errors, 7
overfull/underfull boxes) produced by `pdfTeX` on 2026-09-19 with `acmart` v2.03. The log
confirms the intended options were applied: `Using screen mode`, `Using review mode`,
`Using anonymous mode`, `Using format acmsmall`. The generated `main.pdf`, `main.aux`,
`main.log` etc. are now covered by `.gitignore`.

### Two things to check in `main.tex`

1. **`\usepackage{booktabs}` (line 3) is redundant.** Verified directly in `acmart.dtx`:
   `\RequirePackage{booktabs}` is issued by the class ("Booktabs is now the default").
   ACM asks authors not to reload packages the class already loads. This will not break the
   build, but it is a TAPS-cleanliness item. `mathtools` is *not* loaded by acmart, so that
   line is legitimately needed.
2. **A claim that `\newcommand` triggers a TAPS validation error is unverified.** If it were
   true it would invalidate the manuscript's whole macro design (`\pact`, `\cost`,
   `\generatedinput`, `\generatedfigure`). ACM's site is behind Cloudflare and could not be
   fetched from this environment to confirm. Check
   <https://www.acm.org/binaries/content/assets/publications/taps/latex-best_practices.pdf>
   in a browser before acting on it.

### Structural exemplars in the same format

These are real `acmsmall`/PACMSE papers whose heading sequences were read from the LaTeX
source, not inferred. DOIs verified against Crossref.

| Paper | Venue (verified) | DOI | Section tail |
| --- | --- | --- | --- |
| Event-B Agent: Towards LLM Agent for Formal Model Synthesis and Repair | PACMSE 3(FSE):4804–4826, 2026 | [10.1145/3808218](https://doi.org/10.1145/3808218) | Threats to Validity → Conclusion → **Data Availability** |
| Software Fairness Dilemma: Is Bias Mitigation a Zero-Sum Game? | PACMSE 2(FSE):1780–1801, 2025 | [10.1145/3729350](https://doi.org/10.1145/3729350) | Conclusion → Data Availability → Acknowledgments |
| SWE-Debate: Competitive Multi-Agent Debate for Software Issue Resolution | ICSE 2026:1380–1392 (uses `sigconf`, not `acmsmall`) | [10.1145/3744916.3787810](https://doi.org/10.1145/3744916.3787810) | Threats to Validity → Related Work → Conclusion |

**Event-B Agent is the closest format analogue**: identical `acmsmall` option line and the
exact FSE-mandated tail `Threats to Validity → Conclusion → Data Availability`. Its structure
is Introduction; Motivation (Motivating Example; Problem Statement); Preliminary; Methodology;
Evaluation (RQ1–RQ4); Related Work; Threats to Validity; Conclusion; Data Availability. Its
arXiv LaTeX source is at <https://arxiv.org/e-print/2605.17475>.

**SWE-Debate is the closest multi-agent analogue** and the best model for a literal "Problem
Formulation" subsection: Introduction; Motivation; Methodology (Problem Formulation; …);
Experimental Setup; Results (RQ1–RQ4); Discussion; Threats to Validity; Related Work;
Conclusion.

Two structural warnings:

1. **No FSE/PACMSE exemplar uses a standalone top-level `Analysis` or `Theory` section.**
   The pattern is to fold the formal analysis into the Mechanism section, or into a
   `Preliminary` section plus an appendix. `main.tex` currently has `\section{Analysis}` as a
   top-level section — worth reconsidering, or at least worth knowing it is atypical.
2. **Do not copy SMForecaster (TOSEM 2025).** It places `Data Availability` as a subsection
   *before* the Conclusion, which is the opposite of what FSE 2027 requires.

Also verified while checking venues: **ASE is not a usable source of format exemplars** — ASE
2025 proceedings are IEEE-published and use `IEEEtran`, not `acmart`.

---

## Part 2 — Closest same-topic work, with verified section structure

These are the papers a reviewer is most likely to know and compare against. All were
verified against their arXiv abstract pages; **all are preprints**, so none is a same-format
`acmsmall` exemplar — use them for Related Work and for content, not for layout.

### 2.1 The six closest systems

| Key | Title | Authors | arXiv | Formal model | Threats section |
| --- | --- | --- | --- | --- | --- |
| `coagent2026` | CoAgent: Concurrency Control for Multi-Agent Systems | Lyu, Zhang, Wu, Wei, Chen (SJTU) | [2606.15376](https://arxiv.org/abs/2606.15376) | system model + serializability argument | none |
| `claimplane2026` | Claim Plane: Reliability Gains and the Limits of Selective Concurrency for Parallel Coding Agents | Nikolaev | [2608.00947](https://arxiv.org/abs/2608.00947) | spec only, no theorem | §7 |
| `codecrdt2025` | CodeCRDT: Observation-Driven Coordination for Multi-Agent LLM Code Generation | Pugachev | [2510.18893](https://arxiv.org/abs/2510.18893) | small formal core | §5.4 |
| `hivemind2026` | HiveMind: OS-Inspired Scheduling for Concurrent LLM Agent Workloads | Agyemang et al. (KNUST) | [2604.17111](https://arxiv.org/abs/2604.17111) | none | §7.2 Limitations |
| `atm2026` | ATM: CID-Brokered Pre-Write Admission for Multi-Agent Code Co-Synthesis | Huang | [2607.00041](https://arxiv.org/abs/2607.00041) | Definitions + Props, explicitly not proved | §4.7 |
| `governrepo2026` | Govern the Repository, Not the Agent: Measuring Ecosystem-Level Risk in AI-Native Software | Russo (Aalborg) | [2606.28235](https://arxiv.org/abs/2606.28235) | statistical, not a CS theorem | §VII |

`coagent2026` is already cited as `[28]` in the proposal bibliography and is described there
as "the closest published system and PACT's hardest comparator". It is *submitted to ATC 2026*,
not accepted; the proposal's `[28]` entry should be corrected to say preprint.

`governrepo2026` is the strongest real-repository empirical paper of the set (930,292
agent-authored PRs, 116,211 repos, multilevel ICC 0.30 vs 0.16 for humans). Its
construct/internal/external/conclusion validity structure is worth imitating.

### 2.2 Why the two newest ones matter for positioning

`claimplane2026` and `atm2026` both occupy the **pre-write admission** niche and cite each
other as "the closest contemporaneous pre-write system". This is the main positioning risk:
the manuscript's contribution is a *pricing* mechanism over a static allocation, whereas both
of these are *admission/serialization* mechanisms. The distinction the Related Work section
must draw is decision timing and decision basis, not the conflict channel — CoAgent decides
after agents collide, and Claim Plane/ATM decide on declared scope before writes, while PACT
prices externalities so no central arbiter has to admit or reject at all.

### 2.3 Search result: the target paper has no public record, and the name now collides

An exact-phrase arXiv API query for `"Potential-Game Coordination"` and a title query for
`"Static Allocation of Concurrent Software Tasks"` both return zero results, and none of the
six papers above cites the manuscript. That is expected for an unpublished draft. But two
unrelated 2026 works now use the PACT name *and* game theory:

- **PACT: Potential Differential Game-Based Multi-Agent Coordination for Time-Critical
  Missions** — Aramyan, Madhavan, Banik, Bakaryan, Hovakimyan; AIAA SciTech 2026,
  DOI [10.2514/6.2026-2168](https://doi.org/10.2514/6.2026-2168). UAV domain; cites
  Monderer & Shapley.
- **Pact: A Choreographic Language for Agentic Ecosystems** — Gopinathan, Feser, Naim, Tavares,
  Bingham; CP 2026 workshop at PLDI 2026, [arXiv:2605.03143](https://arxiv.org/abs/2605.03143).
  Maps agentic protocols to a formal game.

Expect a name-collision question in review. Both should be cited and explicitly distinguished,
or the acronym reconsidered before the camera-ready title is frozen.

---

## Part 2b — The four papers that most constrain the novelty claim

Found by a separate search pass; full buckets, metadata and verified DOIs are in
`docs/research/2026-09-19-related-work-theory-and-pricing.md`.

1. **Caragiannis, Kaklamanis, Kanellopoulos, "Taxes for Linear Atomic Congestion Games",
   ACM TALG 7(1), 2010, DOI [10.1145/1868237.1868251](https://doi.org/10.1145/1868237.1868251).**
   Closest on the *analysis* axis: finite atomic congestion games plus taxes giving price of
   anarchy 1. This is the nearest precedent for the manuscript's central accounting claim.
2. **Hanaka, Melissinos, Ono, "Game-Theoretic and Algorithmic Analyses of Multi-Agent Routing
   under Crossing Costs", AAMAS 2026, DOI [10.65109/KETH5148](https://doi.org/10.65109/KETH5148).**
   Closest precedent for the *pairwise* conflict/exposure price: cost depends on pairs of
   agents crossing. Must be cited, or a reviewer will raise it.
3. **Georgiou, "The Price of Anarchy in Disaggregated Inference", arXiv:2606.17081 (2026).**
   Closest on the *modern LLM-workload* axis: a real congestion game with externalities over
   prefill/decode GPU pools, with measured price of anarchy on a B200 cluster. Different
   channel (inference serving, not repository), but it is the contemporaneous LLM-workload
   congestion game.
4. **Mumcu & Yilmaz, "Socially-Weighted Alignment: A Game-Theoretic Framework for Multi-Agent
   LLM Systems", arXiv:2602.14471 (2026).** Closest on *externality internalization inside an
   LLM agent*: a shared-resource congestion game with an internalization parameter λ and a
   critical threshold λ* = (n − β)/(n − 1).

Also relevant: **Wang, "A Stackelberg Framework for Resource-Aware LLM Agents",
arXiv:2606.23026** — leader–follower rather than simultaneous-move, so it contrasts with the
potential-game framing rather than competing with it. And **Maddux, Ouhamma, Kamgarpour,
"Finite-time convergence to an ε-efficient Nash equilibrium in potential games",
arXiv:2405.15497** — gives the modern finite-time log-linear rate the Analysis section would
otherwise have to derive.

No located work combines a finite exact potential game over repository replicas × validation
workers, a two-price congestion-plus-pairwise-conflict mechanism, the identity "priced local
cost difference equals change in social cost", and price of stability one on a software
engineering workload. Nothing was found on congestion or potential games for CI/build-farm or
parallel test-suite execution at all — worth stating as an explicit gap.

---

## Part 3 — Theory citation pool

These are the entries the Analysis section needs. Metadata below is copied from the
proposal bibliography and is **unverified** until checked against the primary source, with two
exceptions noted inline.

**Already found wrong in the proposal bibliography:** it lists Sandholm, "Evolutionary
Implementation and Congestion Pricing", as *Econometrica* 70(6):2421–2454. Crossref returns
**Review of Economic Studies 69:667–689, 2002**, DOI
[10.1111/1467-937X.t01-1-00026](https://doi.org/10.1111/1467-937X.t01-1-00026). The proposal
appears to have conflated it with Sandholm's *Econometrica* 70:2265–2294 paper on stochastic
fictitious play. This is direct evidence for re-verifying the whole pool rather than trusting
the PDF.

| Candidate key | Work | Venue / year |
| --- | --- | --- |
| `rosenthal1973` | A Class of Games Possessing Pure-Strategy Nash Equilibria | IJGT 2(1):65–67, 1973 — **already verified in `reference-audit.md`** |
| `monderer1996` | Potential Games | GEB 14(1):124–143, 1996 — **already verified in `reference-audit.md`** |
| `milchtaich1996` | Congestion Games with Player-Specific Payoff Functions | GEB 13(1):111–124, 1996 |
| `mavronicolas2007` | Congestion Games with Player-Specific Constants | MFCS 2007, LNCS 4708:633–644 |
| `christodoulou2005` | The Price of Anarchy of Finite Congestion Games | STOC 2005, 67–73 |
| `awerbuch2005` | The Price of Routing Unsplittable Flow | STOC 2005, 57–66 |
| `roughgarden2015` | Intrinsic Robustness of the Price of Anarchy | JACM 62(5), 2015 |
| `roughgarden2002` | How Bad Is Selfish Routing? | JACM 49(2):236–259, 2002 |
| `caragiannis2010` | Taxes for Linear Atomic Congestion Games | ACM TALG 7(1), 2010 |
| `blume1993` | The Statistical Mechanics of Strategic Interaction | GEB 5(3):387–424, 1993 |
| `marden2012` | Revisiting Log-Linear Learning: Asynchrony, Completeness and Payoff-Based Implementation | GEB 75(2):788–808, 2012 |
| `sandholm2002` | Evolutionary Implementation and Congestion Pricing | **Review of Economic Studies 69:667–689, 2002** (corrected — proposal says Econometrica 70(6)) |
| `koutsoupias1999` | Worst-Case Equilibria | STACS 1999, LNCS 1563:404–413 |
| `pigou1920` | The Economics of Welfare | Macmillan, 1920 |
| `nisan2007` | Algorithmic Game Theory | Cambridge University Press, 2007 |
| `shoham2008` | Multiagent Systems: Algorithmic, Game-Theoretic, and Logical Foundations | Cambridge University Press, 2008 |
| `daskalakis2009` | The Complexity of Computing a Nash Equilibrium | SIAM J. Comput. 39(1):195–259, 2009 |
| `fabrikant2004` | The Complexity of Pure Nash Equilibria | STOC 2004, 604–612 |

`caragiannis2010` is load-bearing for the paper's *negative* claim: marginal-cost pricing
does not recover the optimum in atomic congestion games — which is why the manuscript claims
price of stability one and explicitly does not claim an improved price of anarchy.

---

## Part 4 — Software-engineering citation pool

| Candidate key | Work | Venue / year |
| --- | --- | --- |
| `owhadikareshk2019` | Predicting Merge Conflicts in Collaborative Software Development | ESEM 2019 |
| `brun2011` | Proactive Detection of Collaboration Conflicts (Crystal) | ESEC/FSE 2011, 168–178 |
| `maddila2022` | ConE: A Concurrent Edit Detection Tool for Large-Scale Software Development | TOSEM 31(2), 2022 |
| `sarma2012` | Palantír: Early Detection of Development Conflicts Arising from Parallel Code Changes | TSE 38(4):889–908, 2012 |
| `guimaraes2012` | Improving Early Detection of Software Merge Conflicts | ICSE 2012, 342–352 |
| `kung1981` | On Optimistic Methods for Concurrency Control | TODS 6(2):213–226, 1981 |
| `memon2017` | Taming Google-Scale Continuous Testing | ICSE-SEIP 2017, 233–242 |
| `elbaum2014` | Techniques for Improving Regression Testing in Continuous Integration Development Environments | FSE 2014, 235–245 |
| `hilton2016` | Usage, Costs, and Benefits of Continuous Integration in Open-Source Projects | ASE 2016, 426–437 |
| `beller2017` | TravisTorrent | MSR 2017, 447–450 — **already verified in `reference-audit.md`** |
| `ogenrwot2026` | AgenticFlict: A Large-Scale Dataset of Merge Conflicts in AI Coding Agent Pull Requests | arXiv:2604.03551 |
| `xu2026` | AI Agent Pull Requests on GitHub: Frequency, Structure, and Merge Conflict Rates | arXiv:2607.04697 |
| `schesch2026` | Merge-Bench: Resolve Merge Conflicts with Large Language Models | arXiv:2605.25890 |
| `geng2026` | Effective Strategies for Asynchronous Software Engineering Agents (CAID) | arXiv:2603.21489 |
| `concur2026` | CONCUR: High-Throughput Agentic Batch Inference of LLM via Congestion-Based Concurrency Control | arXiv:2601.22705 |
| `ghodsi2011` | Dominant Resource Fairness | NSDI 2011 |
| `holm1979` | A Simple Sequentially Rejective Multiple Test Procedure | Scand. J. Stat. 6(2):65–70, 1979 |
| `mcnemar1947` | Note on the Sampling Error of the Difference Between Correlated Proportions | Psychometrika 12(2):153–157, 1947 |
| `efron1993` | An Introduction to the Bootstrap | Chapman & Hall/CRC, 1993 |
| `gelman2006` | Data Analysis Using Regression and Multilevel/Hierarchical Models | Cambridge University Press, 2006 |
| `bates2015` | Fitting Linear Mixed-Effects Models Using lme4 | J. Stat. Softw. 67(1):1–48, 2015 |
| `hilbe2011` | Negative Binomial Regression (2nd ed.) | Cambridge University Press, 2011 |

`ogenrwot2026` is the measurement that makes the problem real (142K+ agent PRs, 27.67%
merge-conflict rate). `xu2026` is the number that cuts against the paper: cross-agent
co-active pairs are only 0.5% of co-active pairs, though they conflict at 41.7% vs 19.8%.
Both must appear honestly, not selectively.

---

## Part 5 — Agentic-SE systems (context only, not comparators)

The manuscript plan removed the real-agent study from evaluated scope. These stay as
Related Work context only: `swebench2024` (ICLR 2024), `sweagent2024` (NeurIPS 2024),
`openhands2024`, `metagpt2024` (ICLR 2024), `chatdev2024` (ACL 2024), `agentless2024`,
`hyperagent2024`, `sweagent-smith2025`, `swesearch2024`, `swebench-pro2025`,
`swe-evo2025`, `compileagent2025`, `defects4j2014`, plus the OpenAI
SWE-bench Verified statements.

---

## Part 6 — Actions this file implies

1. Re-verify the Part 3 and Part 4 entries against their primary sources and add each to
   `manuscript/reference-audit.md` before it enters `references.bib`.
2. Correct the proposal's `[28]` CoAgent entry: submitted to ATC 2026, not accepted.
3. Decide on the acronym collision risk before the camera-ready title is frozen.
4. Add the two missing Related Work channels that Part 2 surfaces: pre-write admission
   (`claimplane2026`, `atm2026`) as the closest competing design, and repository-level risk
   measurement (`governrepo2026`) as the empirical framing.
5. Remove the redundant `\usepackage{booktabs}` from `main.tex`, or record why it stays.
6. Cite Hanaka et al. (AAMAS 2026) for the pairwise-conflict price, and Caragiannis et al.
   (TALG 2010) for taxes ⇒ price of anarchy one. These are the two citations a reviewer is
   most likely to ask for.
7. Reconsider `\section{Analysis}` as a top-level section: no FSE/PACMSE exemplar checked uses
   that shape. Either keep it deliberately or fold it into the Mechanism section plus an
   appendix, as Event-B Agent does.
8. Install current `acmart` (2.20) before the camera-ready build; the local 2.03 predates the
   acmsmall conference-headings change that FSE needs.
