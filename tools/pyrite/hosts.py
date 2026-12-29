"""The sites many employers share for hiring: the boards Pyrite reads, and other applicant tracking systems.

An address on one of these says nothing of whose it is. Greenhouse, say, posts and mails for every employer on it, so a
link there doesn't make Greenhouse the employer, and mail from it is about a job only when it names the company. A
board Pyrite learns to read goes in BOARDS, and a test fails until it does.
"""
import re
from functools import lru_cache

# Oracle Recruiting mails from <pod>.fa.sender@workflow.mail.<data center>.cloud.oracle.com, as Oracle's own page on its mail's
# security gives it. A "*" is any one part of a name. The rest of oracle.com is the company's own.
ORACLE_MAIL = "workflow.mail.*.cloud.oracle.com"
# Each kind of board Pyrite reads, as `discover.BOARD_KINDS` names it, with the domains it posts and mails from.
BOARDS = {
    "greenhouse": ("greenhouse.io", "greenhouse-mail.io"),
    "lever": ("lever.co",),
    "ashby": ("ashbyhq.com",),
    "smartrecruiters": ("smartrecruiters.com",),
    "recruitee": ("recruitee.com",),
    "personio": ("personio.de", "personio.com"),
    "teamtailor": ("teamtailor.com",),
    "workable": ("workable.com",),
    "workday": ("myworkday.com", "myworkdayjobs.com", "myworkdaysite.com", "workday.com"),
    "oracle": ("oraclecloud.com", ORACLE_MAIL),
}
# Applicant tracking systems whose boards Pyrite doesn't read.
OTHER_SYSTEMS = (
    "bamboohr.com", "breezy.hr", "dover.com", "eightfold.ai", "gem.com", "icims.com", "jazz.co", "jazzhr.com", "jobvite.com",
    "paradox.ai", "rippling.com", "successfactors.com", "successfactors.eu", "taleo.net",
)
# More of them, and payroll services that also run job sites. One of these sending a mail says nothing against its being a
# scam, so its wording is judged like anyone's.
PAYROLL_AND_SMALLER = (
    "adp.com", "applicantpro.com", "applicantstack.com", "applytojob.com", "avature.net", "clearcompany.com", "comeet.co",
    "csod.com", "isolvedhire.com", "jobscore.com", "paycomonline.net", "paylocity.com", "pinpointhq.com",
    "recruitingbypaycor.com", "ultipro.com",
)
# Addresses a hiring system's mail comes from, with less to go by than its own pages naming the very one it sends from. Workable's
# help says to allow workablemail.com and gives no address on it. greenhouse-jobs.com isn't among the senders Greenhouse's help
# lists, though its mail is signed as its own. So neither is called a fake and neither is trusted: mail from one shows only
# where it names an employer you applied to, and with no label.
UNPROVEN = ("greenhouse-jobs.com", "workablemail.com")
# Services an employer sends an interview's day, a test or an offer through: scheduling, assessments and signatures. Anyone
# may have an account on one, so mail from it is never surely an employer's, and one earns no trust as a hiring system does.
SCHEDULING = ("calendly.com", "cronofy.com", "goodtime.io", "modernloop.io")
TESTING = (
    "codesignal.com", "coderbyte.com", "coderpad.io", "codility.com", "hackerearth.com", "hackerrank.com", "hackerrankforwork.com",
    "hirevue.com", "karat.com", "sparkhire.com", "testgorilla.com",
)
SIGNING = ("adobesign.com", "docusign.com", "docusign.net", "dropboxsign.com", "echosign.com", "hellosign.com", "pandadoc.com")
SERVICES = SCHEDULING + TESTING + SIGNING
# Companies employers have run a background check once there's an offer, by the domain each has its own site and mail at. An
# address here earns no trust: a warning stays one, and only what it says to do changes, for an employer whose offer you
# have (mail.background_check).
SCREENING = {
    "checkr.com": "Checkr", "fadv.com": "First Advantage", "goodhire.com": "GoodHire", "hireright.com": "HireRight", "sterlingcheck.com": "Sterling",
}
TRUSTED = tuple(sorted({domain for domains in BOARDS.values() for domain in domains} | set(OTHER_SYSTEMS)))
# Those whose address never says whose mail it is, so only the employer's name in the mail does.
SAY_NO_NAME = (ORACLE_MAIL, *UNPROVEN)
SHARED = tuple(sorted({*TRUSTED, *PAYROLL_AND_SMALLER, *UNPROVEN}))


@lru_cache(maxsize=64)
def _pattern(domain: str) -> re.Pattern[str]:
    return re.compile(rf"(?:.*\.)?{re.escape(domain).replace(re.escape('*'), '[a-z0-9-]+')}")


def within(host: str, domains) -> bool:
    """Whether a host is one of these domains or under one. A "*" in a domain is any one part of a name."""
    return _within(host, tuple(domains))


@lru_cache(maxsize=8192)
def _within(host: str, domains: tuple[str, ...]) -> bool:
    """`within`, kept, since a mail check asks the same of each message for every application."""
    return any(host == domain or host.endswith(f".{domain}") or "*" in domain and _pattern(domain).fullmatch(host) is not None
               for domain in domains)
