# Reference audit

This ledger records bibliography entries that are allowed in the manuscript. Each
entry has been checked against a publisher record or an author-maintained primary
source before inclusion. Missing archival fields are omitted rather than inferred.

| Key | Primary source | Verified fields | Verified on |
|---|---|---|---|
| `rosenthal1973` | https://doi.org/10.1007/BF01737559 | author, title, journal, year, volume, pages, DOI | 2026-09-19 |
| `monderer1996` | https://doi.org/10.1006/game.1996.0044 | authors, title, journal, year, volume, issue, pages, DOI | 2026-09-19 |
| `beller2017` | https://doi.org/10.1109/MSR.2017.24 | authors, title, venue, year, pages, DOI | 2026-09-19 |
| `christodoulou2005` | https://doi.org/10.1145/1060590.1060600 | authors, title, venue, year, pages, DOI | 2026-09-20 |
| `cole2003` | https://doi.org/10.1145/780542.780618 | authors, title, venue, year, pages, DOI | 2026-09-20 |
| `caragiannis2010` | https://doi.org/10.1145/1868237.1868251 | authors, title, journal, year, volume, issue, article pages, DOI | 2026-09-20 |
| `qian2024chatdev` | https://aclanthology.org/2024.acl-long.810/ | authors, title, venue, year, pages, DOI | 2026-09-20 |
| `brindescu2020` | https://doi.org/10.1007/s10664-019-09735-4 | authors, title, journal, year, volume, issue, pages, DOI | 2026-09-20 |
| `anchundia2020` | https://ieeexplore.ieee.org/document/8951162/ | authors, title, journal, year, volume, pages, DOI | 2026-09-20 |

Do not add a citation to `references.bib` until this ledger records the corresponding
primary-source check.

## Related-work expansion — verified 2026-09-21

The records below were checked before adding their bibliography entries or citations.
For online proceedings without archival pagination, paper-local PDF page numbers are
not used as proceedings page ranges. All nine existing entries above are retained;
this expansion brings the bibliography to 18 entries.

| Key | Authors and title | Venue, year, pages/article | Primary verification sources and notes |
|---|---|---|---|
| `brun2011` | Yuriy Brun; Reid Holmes; Michael D. Ernst; David Notkin. **Proactive Detection of Collaboration Conflicts** | ESEC/FSE, 2011, 168–178 | [Author bibliography](https://people.cs.umass.edu/~brun/pubs.php?bib=pubs%2Fbrun.bib&key=Brun11fse) verifies authors, title, full venue, year, pages and DOI **10.1145/2025113.2025139**; [author PDF](https://www.cs.ubc.ca/~rtholmes/papers/fse_2011_brun.pdf) verifies speculative version-control analysis, build/test conflicts and Crystal. |
| `lessenich2018` | Olaf Leßenich; Janet Siegmund; Sven Apel; Christian Kästner; Claus Hunsen. **Indicators for Merge Conflicts in the Wild: Survey and Empirical Study** | Automated Software Engineering 25, 2018, 279–313 | [Publisher record](https://link.springer.com/article/10.1007/s10515-017-0227-0) verifies authors, title, volume, pages and DOI **10.1007/s10515-017-0227-0**. Use issue year 2018, not online-first year 2017; issue number omitted. Abstract supports the negative finding for the seven studied indicators, not a universal impossibility claim. |
| `zimmermann2004` | Thomas Zimmermann; Peter Weißgerber; Stephan Diehl; Andreas Zeller. **Mining Version Histories to Guide Software Changes** | Proceedings of the 26th International Conference on Software Engineering, IEEE Computer Society, 2004, 563–572 | [Author institution record](https://www.st.cs.uni-saarland.de/publications/details/zimmermann-icse-2004/) verifies full venue, publisher, year and pages; [author PDF](https://thomas-zimmermann.com/publications/files/zimmermann-icse-2004.pdf) verifies author spelling and history-based change recommendation. DOI omitted because a primary DOI record was not accessible. |
| `sarma2003` | Anita Sarma; Zahra Noroozi; André van der Hoek. **Palantír: Raising Awareness among Configuration Management Workspaces** | Proceedings of the 25th International Conference on Software Engineering, 2003, 444–454 | [Author publication list](https://web.engr.oregonstate.edu/~sarmaa/publications/) verifies venue, year and pages; [author PDF](https://web.engr.oregonstate.edu/~sarmaa/wp-content/uploads/2020/08/01201222.pdf) verifies full authors, title and workspace-awareness mechanism. DOI omitted because its primary landing page was inaccessible. |
| `hong2024metagpt` | Sirui Hong; Mingchen Zhuge; Jonathan Chen; Xiawu Zheng; Yuheng Cheng; Jinlin Wang; Ceyao Zhang; Zili Wang; Steven Yau; Zijuan Lin; Liyang Zhou; Chenyu Ran; Lingfeng Xiao; Chenglin Wu; Jürgen Schmidhuber. **MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework** | International Conference on Learning Representations, 2024; no archival page range/article number shown | [Official ICLR proceedings](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6507b115562bb0a305f1958ccc87355a-Abstract-Conference.html) verifies authors, title, venue, year, role assignment and standardized workflows. Author names follow this proceedings record (Steven Yau); capitalization normalized. No DOI or pagination invented. |
| `wu2024autogen` | Qingyun Wu; Gagan Bansal; Jieyu Zhang; Yiran Wu; Beibin Li; Erkang Zhu; Li Jiang; Xiaoyun Zhang; Shaokun Zhang; Jiale Liu; Ahmed Awadallah; Ryen W. White; Doug Burger; Chi Wang. **AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversations** | Conference on Language Modeling, 2024; no archival page range/article number shown | [Author-hosted final COLM PDF](https://www.microsoft.com/en-us/research/wp-content/uploads/2023/08/LLM_agent.pdf), title page and abstract. The final PDF includes Jiale Liu and plural **Conversations**, unlike the older Microsoft landing-page metadata; the entry follows the final paper. No DOI or proceedings pagination invented. |
| `gligoric2015` | Milos Gligoric; Lamyaa Eloussi; Darko Marinov. **Practical Regression Test Selection with Dynamic File Dependencies** | International Symposium on Software Testing and Analysis, 2015, 211–222 | [Authors' artifact citation](https://github.com/gliga/ekstazi/blob/master/README.md#research) verifies authors, title, venue, year and pages; [author PDF](https://users.ece.utexas.edu/~gligoric/papers/GligoricETAL15Ekstazi.pdf) verifies the dynamic file-dependency test-selection decision and testing-time objective. DOI omitted because the primary record was inaccessible. |
| `ousterhout2013` | Kay Ousterhout; Patrick Wendell; Matei Zaharia; Ion Stoica. **Sparrow: Distributed, Low Latency Scheduling** | Proceedings of the Twenty-Fourth ACM Symposium on Operating Systems Principles, 2013, 69–84 | [Official SIGOPS paper](https://sigops.org/s/conferences/sosp/2013/papers/p69-ousterhout.pdf) and [program](https://www.sigops.org/s/conferences/sosp/2013/program.html) verify authors, title, venue, year, printed page range, DOI **10.1145/2517349.2522716**, and decentralized queue-aware scheduling. This is a general cluster scheduler, not a repository-specific or CI evaluation. |
| `karypis1998` | George Karypis; Vipin Kumar. **A Fast and High Quality Multilevel Scheme for Partitioning Irregular Graphs** | SIAM Journal on Scientific Computing 20(1), 1998, 359–392 | [Authors' institution record](https://experts.umn.edu/en/publications/a-fast-and-high-quality-multilevel-scheme-for-partitioning-irregu/) verifies authors, title, venue, year, volume, issue, pages and DOI **10.1137/S1064827595287997**. Graph partitioning balances vertex groups and minimizes cuts; it is not an interchangeable conflict-separation objective. |

Scope check: these sources support decision-problem comparisons and the motivation
for a structural proxy. None establishes that PACT's co-change weights predict merge
failures, that modeled delays are seconds, or that PACT improves execution outcomes.
The bounded novelty statement is an author synthesis of the compared decision
problems; no exhaustive priority or “first” claim is made.
