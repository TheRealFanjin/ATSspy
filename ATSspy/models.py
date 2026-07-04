from abc import abstractmethod, ABC
from dataclasses import dataclass
from datetime import datetime
from typing import Literal


ATS = Literal[
    "ashby",
    "greenhouse",
    "lever",
    "oracle",
    "smartrecruiters",
    "workday",
]


@dataclass(frozen=True)
class JobPosting:
    company: str
    title: str
    url: str
    date: datetime | str | None
    location: str
    id: str
    raw: dict


@dataclass(frozen=True)
class CompanyEntry(ABC):
    company: str
    ats_type: ATS
    last_verified: int

    @property
    @abstractmethod
    def careers_url(self) -> str: ...

    @property
    @abstractmethod
    def api_endpoint(self) -> str: ...


@dataclass(frozen=True)
class WorkdayEntry(CompanyEntry):
    tenant: str
    dc: str
    domain: str
    site: str

    @property
    def careers_url(self) -> str:
        return f"https://{self.tenant}.{self.dc}.{self.domain}.com/{self.site}"

    @property
    def api_endpoint(self) -> str:
        # The subdomain keeps hyphens, but Workday's CXS API path always wants
        # the tenant segment underscored (seen on vendor-hosted tenants like
        # osv-<company>/vhr-<company>, and plain ones like sallie-mae) — the
        # hyphenated form 422s even though the subdomain and browser both work.
        api_tenant = self.tenant.replace("-", "_")
        return f"https://{self.tenant}.{self.dc}.{self.domain}.com/wday/cxs/{api_tenant}/{self.site}/jobs"


@dataclass(frozen=True)
class GreenhouseEntry(CompanyEntry):
    slug: str

    @property
    def careers_url(self) -> str:
        return f"https://job-boards.greenhouse.io/{self.slug}"

    @property
    def api_endpoint(self) -> str:
        return f"https://boards-api.greenhouse.io/v1/boards/{self.slug}/jobs"


@dataclass(frozen=True)
class LeverEntry(CompanyEntry):
    slug: str

    @property
    def careers_url(self) -> str:
        return f"https://jobs.lever.co/{self.slug}"

    @property
    def api_endpoint(self) -> str:
        return f"https://api.lever.co/v0/postings/{self.slug}?mode=json"


@dataclass(frozen=True)
class AshbyEntry(CompanyEntry):
    slug: str

    @property
    def careers_url(self) -> str:
        return f"https://jobs.ashbyhq.com/{self.slug}"

    @property
    def api_endpoint(self) -> str:
        return f"https://api.ashbyhq.com/posting-api/job-board/{self.slug}"


@dataclass(frozen=True)
class SmartRecruitersEntry(CompanyEntry):
    slug: str

    @property
    def careers_url(self) -> str:
        return f"https://jobs.smartrecruiters.com/{self.slug}"

    @property
    def api_endpoint(self) -> str:
        return f"https://api.smartrecruiters.com/v1/companies/{self.slug}/postings"


@dataclass(frozen=True)
class OracleEntry(CompanyEntry):
    # `host` is the tenant's Fusion domain, e.g. "eeho.fa.us2.oraclecloud.com".
    # `site_number` is the API-side siteNumber (e.g. "CX_1"), which the careers URL
    # path accepts and redirects to the tenant's human site code server-side.
    host: str
    site_number: str

    @property
    def careers_url(self) -> str:
        return f"https://{self.host}/hcmUI/CandidateExperience/en/sites/{self.site_number}"

    @property
    def api_endpoint(self) -> str:
        return f"https://{self.host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"


ENTRY_CLASSES = {
    "workday": WorkdayEntry,
    "greenhouse": GreenhouseEntry,
    "lever": LeverEntry,
    "ashby": AshbyEntry,
    "smartrecruiters": SmartRecruitersEntry,
    "oracle": OracleEntry,
}
