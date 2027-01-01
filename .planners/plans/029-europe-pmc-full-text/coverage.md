# Coverage on the sample

Measured 2027-01-01. Each group is a random draw of 30 from OpenAlex (`sample=30`, `seed=29`),
limited to articles with a DOI. Three DOIs fell in both groups, so there are 57 distinct works.

| Group | Drawn from | Works in OpenAlex | OpenAlex filter |
|---|---|---|---|
| A | Open works with a PubMed Central or Europe PMC location | 9,810,206 | `locations.source.id:S2764455111\|S4306400806,is_oa:true,has_doi:true,type:article` |
| B | Works whose best open location is one of those two | 2,255,028 | `best_oa_location.source.id:S2764455111\|S4306400806,has_doi:true,type:article` |

Group B is where a new route could help: a work in group A usually has a publisher's copy too.

## Totals

| | Group A | Group B |
|---|---|---|
| `oa_locations` lists only archive pages | 3 of 30 (10%, 95% interval 3-26%) | 29 of 30 (97%, 95% interval 83-99%) |
| OpenAlex record carries the PMCID | 30 of 30 (100%, 95% interval 89-100%) | 30 of 30 (100%, 95% interval 89-100%) |
| Europe PMC finds the DOI | 30 of 30 (100%, 95% interval 89-100%) | 29 of 30 (97%, 95% interval 83-99%) |
| The two PMCIDs agree | 30 of 30 (100%, 95% interval 89-100%) | 29 of 30 (97%, 95% interval 83-99%) |
| Europe PMC's open-access flag is `Y` | 24 of 30 (80%, 95% interval 63-90%) | 3 of 30 (10%, 95% interval 3-26%) |
| XML in NCBI's cloud service | 25 of 30 (83%, 95% interval 66-93%) | 9 of 30 (30%, 95% interval 17-48%) |
| PDF in NCBI's cloud service | 24 of 30 (80%, 95% interval 63-90%) | 3 of 30 (10%, 95% interval 3-26%) |
| XML there for an author manuscript outside the open-access subset | 1 of 30 (3%, 95% interval 1-17%) | 6 of 30 (20%, 95% interval 10-37%) |
| No full text for a program | 5 of 30 (17%, 95% interval 7-34%) | 21 of 30 (70%, 95% interval 52-83%) |

The open-access flag at Europe PMC and the one in NCBI's metadata disagreed on 0 works.

## Group A

Found, PMCID, flag, and license are Europe PMC's; manuscript and full text are NCBI's cloud service.

| DOI | Year | Found | PMCID | Open-access flag | License | Manuscript | Full text |
|---|---|---|---|---|---|---|---|
| 10.3389/fcimb.2017.00093 | 2017 | yes | PMC5362927 | Y | cc by | no | XML + PDF |
| 10.1093/sleepadvances/zpad055 | 2023 | yes | PMC10838125 | Y | cc by | no | XML + PDF |
| 10.1155/2014/908984 | 2014 | yes | PMC4809392 | Y | cc by | no | XML + PDF |
| 10.1038/s41598-026-37762-x | 2026 | yes | PMC12923514 | Y | cc by-nc-nd | no | XML + PDF |
| 10.1177/003591575504801229 | 1955 | yes | PMC1919321 | N | none | no | none |
| 10.1371/journal.pone.0280225 | 2023 | yes | PMC9974125 | Y | cc by | no | XML + PDF |
| 10.1136/bmjopen-2022-061909 | 2022 | yes | PMC9685251 | Y | cc by-nc | no | XML + PDF |
| 10.5090/kjtcs.2015.48.1.40 | 2015 | yes | PMC4333849 | Y | cc by-nc | no | XML + PDF |
| 10.1016/j.redox.2015.05.005 | 2015 | yes | PMC4477046 | Y | cc by-nc-nd | no | XML + PDF |
| 10.1371/journal.pone.0324700 | 2025 | yes | PMC12173352 | Y | cc by | no | XML + PDF |
| 10.7759/cureus.94745 | 2025 | yes | PMC12619675 | Y | cc by | no | XML + PDF |
| 10.1136/jnnp.46.10.963 | 1983 | yes | PMC1027613 | N | none | no | none |
| 10.1038/s41598-019-44685-3 | 2019 | yes | PMC6546734 | Y | cc by | no | XML + PDF |
| 10.18632/oncotarget.4985 | 2015 | yes | PMC4745742 | Y | cc by | no | XML + PDF |
| 10.5797/jnet.cr.2026-0005 | 2026 | yes | PMC13216167 | Y | cc by-nc | no | XML + PDF |
| 10.1038/sj.bjc.6601677 | 2004 | yes | PMC2410271 | Y | cc by | no | XML + PDF |
| 10.1016/j.jpain.2013.07.018 | 2013 | yes | PMC3855658 | N | none | yes | XML |
| 10.1038/s41598-021-89865-2 | 2021 | yes | PMC8140150 | Y | cc by | no | XML + PDF |
| 10.1021/acs.joc.1c02056 | 2021 | yes | PMC8749955 | Y | cc by | no | XML + PDF |
| 10.1002/jmor.21522 | 2022 | yes | PMC10100095 | Y | cc by-nc-nd | no | XML + PDF |
| 10.1016/j.ijscr.2025.112090 | 2025 | yes | PMC12605644 | Y | cc by-nc-nd | no | XML + PDF |
| 10.3390/children10061064 | 2023 | yes | PMC10297359 | Y | cc by | no | XML + PDF |
| 10.3892/ol.2016.4793 | 2016 | yes | PMC4950876 | Y | cc by-nc-nd | no | XML + PDF |
| 10.5114/aoms.2012.30946 | 2012 | yes | PMC3832811 | Y | cc by-nc-nd | no | XML + PDF |
| 10.1111/add.70266 | 2025 | yes | PMC12710897 | Y | cc by-nc-nd | yes | XML + PDF |
| 10.1002/pro.5560040419 | 1995 | yes | PMC2143102 | N | none | no | none |
| 10.1136/jnnp-2017-317338 | 2018 | yes | PMC6031270 | Y | cc by | no | XML + PDF |
| 10.1128/jcm.03298-13 | 2014 | yes | PMC4042787 | N | none | no | none |
| 10.1128/aem.01620-19 | 2019 | yes | PMC6856327 | N | none | no | none |
| 10.1007/s40670-025-02313-y | 2025 | yes | PMC12228605 | Y | cc by | no | XML + PDF |

## Group B

Found, PMCID, flag, and license are Europe PMC's; manuscript and full text are NCBI's cloud service.

| DOI | Year | Found | PMCID | Open-access flag | License | Manuscript | Full text |
|---|---|---|---|---|---|---|---|
| 10.1136/jnnp.46.10.963 | 1983 | yes | PMC1027613 | N | none | no | none |
| 10.1002/pro.5560040419 | 1995 | yes | PMC2143102 | N | none | no | none |
| 10.1128/jcm.03298-13 | 2014 | yes | PMC4042787 | N | none | no | none |
| 10.1093/schbul/sbp058 | 2009 | yes | PMC3004185 | N | none | no | none |
| 10.3109/10903127.2014.896961 | 2014 | yes | PMC4863654 | N | none | yes | XML |
| 10.1111/j.1740-8709.2006.00051.x | 2006 | yes | PMC6860620 | N | none | no | none |
| 10.1007/s10919-008-0066-6 | 2009 | yes | PMC2755301 | N | none | yes | XML |
| 10.1634/theoncologist.2017-0129 | 2017 | yes | PMC5679820 | N | none | no | none |
| 10.1016/j.genrep.2020.100756 | 2020 | yes | PMC7831970 | Y | none | no | XML + PDF |
| 10.1073/pnas.0610975104 | 2007 | yes | PMC1785236 | N | none | no | none |
| 10.1002/gepi.21744 | 2013 | yes | PMC4009698 | N | none | yes | XML |
| 10.1152/ajpheart.01015.2009 | 2010 | yes | PMC2886620 | N | none | no | none |
| 10.1111/pce.70607 | 2026 | yes | PMC13353696 | N | none | no | none |
| 10.1164/rccm.201605-1039oc | 2017 | yes | PMC5328183 | N | none | no | none |
| 10.1007/s11064-010-0353-6 | 2010 | yes | PMC3112469 | N | none | yes | XML |
| 10.1007/s11693-011-9089-0 | 2011 | yes | PMC3234317 | N | none | no | none |
| 10.1007/s12070-025-05497-2 | 2025 | yes | PMC12103392 | N | none | no | none |
| 10.1136/bmj.307.6915.1357-b | 1993 | yes | PMC1679413 | N | none | no | none |
| 10.1136/bmj.2.4894.993 | 1954 | no | none | none | none | no | none |
| 10.1016/j.amp.2021.10.011 | 2021 | yes | PMC8542450 | Y | none | no | XML + PDF |
| 10.1177/0956797611417002 | 2011 | yes | PMC3598590 | N | none | yes | XML |
| 10.1128/aac.31.5.823 | 1987 | yes | PMC174844 | N | none | no | none |
| 10.46292/sci22-00012 | 2022 | yes | PMC9678216 | N | none | no | none |
| 10.1128/iai.70.1.419-421.2002 | 2002 | yes | PMC127626 | N | none | no | none |
| 10.1136/jcp.34.4.412 | 1981 | yes | PMC493303 | N | none | no | none |
| 10.1007/s40841-021-00195-3 | 2021 | yes | PMC7962423 | N | none | no | none |
| 10.1016/j.molimm.2021.06.021 | 2021 | yes | PMC8241658 | Y | none | no | XML + PDF |
| 10.1182/blood-2016-03-705228 | 2016 | yes | PMC5000847 | N | none | no | none |
| 10.1080/87565641.2010.494751 | 2010 | yes | PMC2925297 | N | none | yes | XML |
| 10.1007/s00432-019-03000-3 | 2019 | yes | PMC11810317 | N | none | no | none |
