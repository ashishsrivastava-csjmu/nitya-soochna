// Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
// Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This program is free software: you can redistribute it and/or modify it under the terms of the
// GNU Affero General Public License as published by the Free Software Foundation, either version 3
// of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
// see the LICENSE file for details.
import React, { useEffect, useMemo, useState } from "react";
import {
  Calendar,
  ExternalLink,
  Eye,
  EyeOff,
  FileDown,
  FileText,
  Loader2,
  Search,
  Mail,
  Send,
  Plus,
  Trash2,
  Lock,
  Unlock,
  Key,
  CheckCircle2,
  AlertCircle,
  Clock,
  Phone,
  Shield,
  BookOpen,
  Layers,
  Sparkles,
  Award,
  RefreshCw,
  LogOut,
  History,
  Download
} from "lucide-react";
import "./index.css";

type TabType = "scanner" | "search" | "about" | "admin" | "archive";
type PaperSlug = "all" | "hindustan" | "jagran" | "amar_ujala" | "amrit_vichar" | "inext" | string;   // string = a newspaper added on the Newspapers page
const BUILTIN_PAPERS = ["hindustan", "jagran", "amarujala", "amritvichar", "inext"];
let EXTRA_PAPER_NAMES: Record<string, string> = {};

type PageInfo = {
  paper?: string;
  edition: string;
  editionName?: string;
  pageId: string;
  pageNo: number;
  title?: string;
  thumbnail?: string | null;
  mediumImage?: string | null;
  pageUrl?: string;
};

type PageGroup = {
  edition: { slug: string; name: string; display?: string };
  pages: PageInfo[];
};

type ResultItem = {
  paper?: { name?: string; slug?: string };
  edition?: { name?: string; slug?: string };
  page?: PageInfo;
  storyid?: string;
  orgId?: string;
  title?: string;
  snippet?: string;
  text?: string;
  matchedKeywords?: string[];
  localImage?: string | null;
  clippingUrl?: string | null;
  bbox?: Record<string, number> | number[] | null;
  shareUrl?: string | null;
  confidence?: string;
  reason?: string;
};

type KeywordGroups = {
  university_names: string[];
  people: string[];
  context_words: string[];
  ignore_institutions: string[];
  context_words_trigger: boolean;
};

type Branding = {
  app_name: string;
  app_name_hi: string;
  organisation: string;
  university: string;
  report_title: string;
  sender_name: string;
};

type AppSettings = {
  email_recipients: string[];
  whatsapp_recipients: string[];
  smtp_server: string;
  smtp_port: number;
  smtp_user: string;
  smtp_pass?: string;
  whatsapp_provider: string;
  schedule_time: string;
  scan_editions?: string;
  pages_keep_days?: number;
  branding?: Branding;
  keywords?: KeywordGroups;
  admin_password_set?: boolean;
};

const EMPTY_KEYWORDS: KeywordGroups = {
  university_names: [],
  people: [],
  context_words: [],
  ignore_institutions: [],
  context_words_trigger: false,
};

const DEFAULT_BRANDING: Branding = {
  app_name: "Nitya Soochna",
  app_name_hi: "नित्य सूचना",
  organisation: "Central Library, CSJM University, Kanpur",
  university: "Chhatrapati Shahu Ji Maharaj University, Kanpur",
  report_title: "Daily Media Report",
  sender_name: "Central Library, CSJMU",
};

const KEYWORD_GROUP_META: Array<{ key: keyof Omit<KeywordGroups, "context_words_trigger">; title: string; help: string; placeholder: string }> = [
  { key: "university_names", title: "University names", help: "Every spelling of the University's name. A story must contain one of these (or a person below) to be reported.", placeholder: "e.g. कानपुर विश्वविद्यालय" },
  { key: "people", title: "People (VC, Pro-VC, Registrar …)", help: "Office holders by name. Update this list when a person changes.", placeholder: "e.g. प्रो. विनय कुमार पाठक" },
  { key: "context_words", title: "Context words", help: "Generic words that add confidence only when a name above is also present.", placeholder: "e.g. कुलपति" },
  { key: "ignore_institutions", title: "Other institutions to ignore", help: "Names of other universities/colleges whose news must not be mistaken for ours.", placeholder: "e.g. एचबीटीयू" },
];

const today = new Date().toISOString().slice(0, 10);

function formatJagranDate(ymd: string) {
  const [year, month, day] = ymd.split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${day}-${months[parseInt(month, 10) - 1]}-${year}`;
}

function paperLabel(paper: PaperSlug | string) {
  if (paper === "all") return "All newspapers";
  if (EXTRA_PAPER_NAMES[paper]) return EXTRA_PAPER_NAMES[paper];
  if (paper === "inext") return "Inext";
  if (paper === "jagran") return "Dainik Jagran";
  if (paper === "amar_ujala") return "Amar Ujala";
  if (paper === "amrit_vichar") return "Amrit Vichar";
  return "Hindustan";
}

function imageSrc(item: ResultItem) {
  if (item.localImage) return item.localImage;
  if (item.clippingUrl) return `/api/proxy-image?url=${encodeURIComponent(item.clippingUrl)}`;
  return "";
}

function bboxText(item: ResultItem) {
  if (!item.bbox) return "-";
  if (Array.isArray(item.bbox)) return item.bbox.join(", ");
  const keys = ["left", "top", "right", "bottom"];
  return keys.map(key => item.bbox?.[key]).filter(value => value !== undefined).join(", ");
}

function resultId(item: ResultItem, index: number) {
  return String(item.storyid || item.orgId || `${item.page?.edition}-${item.page?.pageNo}-${index}`);
}

export default function App() {
  const [activeTab, setActiveTab] = useState<TabType>("scanner");
  const [date, setDate] = useState(today);
  const [maxDate, setMaxDate] = useState(today);
  const [paper, setPaper] = useState<PaperSlug>("all");
  const [extraPapers, setExtraPapers] = useState<Array<{ slug: string; name: string }>>([]);
  const [keywords, setKeywords] = useState<string[]>([]);
  const [includeText, setIncludeText] = useState(false);
  const [, setPages] = useState<PageGroup[]>([]);
  const [results, setResults] = useState<ResultItem[]>([]);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [status, setStatus] = useState("Ready to scan Kanpur editions");
  const [busy, setBusy] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [error, setError] = useState("");
  const [scanWarning, setScanWarning] = useState("");
  const [scanStartTime, setScanStartTime] = useState<number | null>(null);
  const [scanElapsedMs, setScanElapsedMs] = useState(0);

  const [isAdmin, setIsAdmin] = useState(false);
  const [adminPasswordInput, setAdminPasswordInput] = useState("");
  const [activeAdminPass, setActiveAdminPass] = useState("");
  const [adminAuthError, setAdminAuthError] = useState("");
  const [settings, setSettings] = useState<AppSettings>({
    email_recipients: [],
    whatsapp_recipients: [],
    smtp_server: "smtp.gmail.com",
    smtp_port: 587,
    smtp_user: "",
    whatsapp_provider: "none",
    schedule_time: "06:00",
  });
  const [settingsStatus, setSettingsStatus] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [smtpPassword, setSmtpPassword] = useState("");
  const [changePassCurrent, setChangePassCurrent] = useState("");
  const [changePassNew, setChangePassNew] = useState("");
  const [changePassConfirm, setChangePassConfirm] = useState("");
  const [passwordChangeStatus, setPasswordChangeStatus] = useState("");
  const [passwordChangeError, setPasswordChangeError] = useState("");

  const [branding, setBranding] = useState<Branding>(DEFAULT_BRANDING);
  const [keywordGroups, setKeywordGroups] = useState<KeywordGroups>(EMPTY_KEYWORDS);
  const [keywordDraft, setKeywordDraft] = useState<Record<string, string>>({});
  const [keywordStatus, setKeywordStatus] = useState("");
  const [brandingDraft, setBrandingDraft] = useState<Branding>(DEFAULT_BRANDING);
  const [schedulerInfo, setSchedulerInfo] = useState<any>(null);
  const [runNowStatus, setRunNowStatus] = useState("");
  const [adminSetupNeeded, setAdminSetupNeeded] = useState(false);
  const [setupPassword, setSetupPassword] = useState("");
  const [setupConfirm, setSetupConfirm] = useState("");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchFrom, setSearchFrom] = useState("");
  const [searchTo, setSearchTo] = useState("");
  const [searchPaper, setSearchPaper] = useState("all");
  const [searchResults, setSearchResults] = useState<any[]>([]);
  const [searchInfo, setSearchInfo] = useState("");
  const [searchBusy, setSearchBusy] = useState(false);
  const [coverage, setCoverage] = useState<any>(null);
  const [clipBusyId, setClipBusyId] = useState<number | null>(null);
  const [clipBasket, setClipBasket] = useState<ResultItem[]>([]);
  const [clipNote, setClipNote] = useState("");
  const [emailTestBusy, setEmailTestBusy] = useState(false);
  const [emailTestResult, setEmailTestResult] = useState("");
  const [archiveDays, setArchiveDays] = useState<Record<string, Record<string, number>>>({});

  const [archiveReports, setArchiveReports] = useState<any[]>([]);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [archiveError, setArchiveError] = useState("");

  const activeResults = useMemo(() => results.filter((item, index) => !excluded.has(resultId(item, index))), [results, excluded]);

  useEffect(() => {
    fetch("/api/config")
      .then(res => res.json())
      .then(data => {
        if (data.today) {
          setDate(data.today);
          setMaxDate(data.today);
        }
        if (Array.isArray(data.keywords)) setKeywords(data.keywords);
        if (data.branding) setBranding({ ...DEFAULT_BRANDING, ...data.branding });
        if (data.papers && typeof data.papers === "object") {
          const extra = Object.values(data.papers as Record<string, { slug: string; name: string; platform?: string }>)
            .filter(p => p && p.slug && !BUILTIN_PAPERS.includes(p.slug))
            .map(p => ({ slug: p.slug, name: p.name }));
          EXTRA_PAPER_NAMES = Object.fromEntries(extra.map(p => [p.slug, p.name]));
          setExtraPapers(extra);
        }
      })
      .catch(() => setStatus("Backend config unavailable"));

    fetchSettings();
  }, []);

  useEffect(() => {
    setPages([]);
    setResults([]);
    setExcluded(new Set());
    setScanWarning("");
    setStatus(`${paperLabel(paper)} selected`);
  }, [paper]);

  function fetchSettings() {
    fetch("/api/settings")
      .then(res => res.json())
      .then(data => {
        if (data && !data.error) {
          setSettings(data);
          if (data.keywords) setKeywordGroups({ ...EMPTY_KEYWORDS, ...data.keywords });
          if (data.branding) {
            setBranding({ ...DEFAULT_BRANDING, ...data.branding });
            setBrandingDraft({ ...DEFAULT_BRANDING, ...data.branding });
          }
          setAdminSetupNeeded(data.admin_password_set === false);
        }
      })
      .catch(() => {});
  }

  useEffect(() => {
    if (activeTab === "search") {
      fetch("/api/search/coverage").then(r => r.json()).then(setCoverage).catch(() => {});
    }
    if (activeTab === "archive") {
      fetch("/api/archive/days?limit=400")
        .then(r => r.json())
        .then((rows: any[]) => {
          const map: Record<string, Record<string, number>> = {};
          if (Array.isArray(rows)) rows.forEach(r => { map[r.date] = r.papers || {}; });
          setArchiveDays(map);
        })
        .catch(() => {});
      setArchiveBusy(true);
      setArchiveError("");
      fetch("/api/reports/history")
        .then(res => res.json())
        .then(data => {
          if (Array.isArray(data)) {
            setArchiveReports(data);
          } else {
            setArchiveError("Invalid data format received.");
          }
        })
        .catch(err => setArchiveError(`Failed to load history: ${err.message}`))
        .finally(() => setArchiveBusy(false));
    }
  }, [activeTab]);

  useEffect(() => {
    let interval: number;
    if (busy && scanStartTime) {
      interval = window.setInterval(() => {
        setScanElapsedMs(Date.now() - scanStartTime);
      }, 100);
    }
    return () => clearInterval(interval);
  }, [busy, scanStartTime]);

  function formatTime(ms: number) {
    const totalSecs = Math.floor(ms / 1000);
    const m = Math.floor(totalSecs / 60);
    const s = totalSecs % 60;
    if (m > 0) return `${m}m ${s}s`;
    return `${s}s`;
  }

  function isFutureDate(value = date) {
    return value > maxDate;
  }

  function showFutureDateWarning(value = date) {
    const message = `Future date paper is not available. Please select ${maxDate} or an older date.`;
    setError(message);
    setStatus(message);
    setPages([]);
    setResults([]);
    setExcluded(new Set());
    setScanWarning("");
  }

  async function loadPagesForPaper(targetPaper: PaperSlug) {
    if (isFutureDate()) {
      showFutureDateWarning();
      return [];
    }
    const editions = targetPaper === "hindustan" ? (settings.scan_editions || "all") : "kanpur";
    const res = await fetch(`/api/pages?paper=${targetPaper}&date=${date}&editions=${encodeURIComponent(editions)}`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    return data.groups || [];
  }

  async function scanNews() {
    if (isFutureDate()) {
      showFutureDateWarning();
      return;
    }
    setBusy(true);
    setScanStartTime(Date.now());
    setScanElapsedMs(0);
    setError("");
    setScanWarning("");
    setResults([]);
    setExcluded(new Set());
    try {
      const papersToScan: PaperSlug[] = paper === "all" 
        ? ["jagran", "hindustan", "amrit_vichar", "amar_ujala", "inext", ...extraPapers.map(p => p.slug)]
        : [paper];

      const found: ResultItem[] = [];
      const seen = new Set<string>();
      const partialPages: Array<{ currentPaper: PaperSlug; group: PageGroup; pageInfo: PageInfo; error?: string }> = [];

      const addResults = (items: ResultItem[] = [], paperKey: PaperSlug) => {
        for (const item of items) {
          const pSlug = item.paper?.slug || paperKey;
          const storyKey = item.storyid || item.orgId || item.localImage || (item.title ? item.title.trim().slice(0, 40) : "") || (item.snippet ? item.snippet.trim().slice(0, 40) : "");
          const id = `${pSlug}:${storyKey}`;
          if (seen.has(id)) continue;
          seen.add(id);
          found.push({
            ...item,
            paper: item.paper || { name: paperLabel(pSlug), slug: pSlug },
          });
        }
        setResults([...found]);
      };

      const scanPage = async (pKey: PaperSlug, group: PageGroup, pageInfo: PageInfo) => {
        const body = {
          paper: pKey,
          date,
          edition: pKey === "hindustan" ? group.edition.slug : "kanpur",
          page: pageInfo,
          keywords,
        };
        const res = await fetch("/api/scan-page", {
          method: "POST",
          headers: { "Content-Type": "application/json; charset=utf-8" },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error(await res.text());
        return res.json();
      };

      for (const pKey of papersToScan) {
        setStatus(`Loading pages for ${paperLabel(pKey)}...`);
        let groups: PageGroup[] = [];
        try {
          groups = await loadPagesForPaper(pKey);
        } catch (err: any) {
          setError(`Failed loading ${paperLabel(pKey)}: ${err?.message || "Unavailable"}`);
          continue;
        }

        for (const group of groups) {
          for (const pageInfo of group.pages || []) {
            setStatus(`${paperLabel(pKey)} page ${pageInfo.pageNo} scanning...`);
            let data: any;
            try {
              data = await scanPage(pKey, group, pageInfo);
            } catch (err: any) {
              partialPages.push({ currentPaper: pKey, group, pageInfo, error: err?.message || "Page scan failed" });
              continue;
            }
            if (Array.isArray(data.results) && data.results.length) {
              addResults(data.results, pKey);
              setStatus(`CSJMU news detected on ${paperLabel(pKey)} page ${pageInfo.pageNo}`);
            }
            if (!Array.isArray(data.results) || data.results.length === 0) {
              if (data.status === "partial" && Number(data.summary?.errors || 0) > 0) {
                partialPages.push({ currentPaper: pKey, group, pageInfo });
              }
            }
          }
        }
      }

      let remainingWarnings = 0;
      if (partialPages.length) {
        setStatus(`Retrying ${partialPages.length} page${partialPages.length === 1 ? "" : "s"} with fetch warnings...`);
        for (const item of partialPages) {
          setStatus(`Retrying ${paperLabel(item.currentPaper)} page ${item.pageInfo.pageNo}...`);
          try {
            const data = await scanPage(item.currentPaper, item.group, item.pageInfo);
            if (Array.isArray(data.results) && data.results.length) addResults(data.results, item.currentPaper);
            if (data.status === "partial" && Number(data.summary?.errors || 0) > 0) remainingWarnings += 1;
          } catch {
            remainingWarnings += 1;
          }
        }
      }
      const warning = remainingWarnings
        ? `${remainingWarnings} page${remainingWarnings === 1 ? "" : "s"} had fetch warnings.`
        : "";
      setScanWarning(warning);
      setStatus(`Scan complete. ${found.length} article${found.length === 1 ? "" : "s"} found across papers.`);
    } catch (err: any) {
      setError(err?.message || "Scan failed");
      setStatus("Scan failed");
    } finally {
      setBusy(false);
    }
  }

  function openEpaper() {
    if (isFutureDate()) {
      showFutureDateWarning();
      return;
    }
    // the server resolves the live e-paper address for the configured edition of any paper (built-in or added)
    const target = paper === "all" ? "hindustan" : paper;
    window.open(`/api/epaper-link?paper=${encodeURIComponent(target)}&date=${date}`, "_blank", "noopener,noreferrer");
  }

  async function fullPdf() {
    if (isFutureDate()) {
      showFutureDateWarning();
      return;
    }
    setPdfBusy(true);
    setStatus("Preparing full paper PDF...");
    try {
      window.location.href = `/api/full-paper?paper=${encodeURIComponent(paper)}&date=${date}`;
      setStatus("Full paper PDF requested.");
    } finally {
      setTimeout(() => setPdfBusy(false), 1200);
    }
  }

  async function exportPdf(): Promise<string | null> {
    setStatus("Exporting report...");
    try {
      const res = await fetch("/api/export-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        body: JSON.stringify({ date, paper, includeText, results: activeResults, warning: scanWarning }),
      });
      if (!res.ok) {
        const errText = await res.text();
        setError(errText);
        setStatus("Export failed");
        return null;
      }
      const data = await res.json();
      setStatus("Report generated.");
      return data.pdf || null;
    } catch (err: any) {
      setError(err?.message || "Export failed");
      setStatus("Export failed");
      return null;
    }
  }

  async function downloadPdf() {
    const pdfUrl = await exportPdf();
    if (pdfUrl) {
      window.open(pdfUrl, "_blank", "noopener,noreferrer");
    }
  }

  async function sendEmailReport() {
    if (!settings.email_recipients || settings.email_recipients.length === 0) {
      setError("No email recipients configured. Please add emails in the Admin Portal.");
      setActiveTab("admin");
      return;
    }
    setEmailBusy(true);
    setStatus("Generating PDF and dispatching email report...");
    try {
      const pdfUrl = await exportPdf();
      const res = await fetch("/api/send-email", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        body: JSON.stringify({
          date,
          pdf: pdfUrl,
          paper,
          includeText,
          results: activeResults,
        }),
      });
      const data = await res.json();
      if (data.ok) {
        setStatus(`Email successfully sent to ${data.sent_to.length} recipient(s)!`);
      } else {
        setError(`Email failed: ${data.error || "Unknown error"}`);
      }
    } catch (err: any) {
      setError(`Email delivery failed: ${err?.message || "Network error"}`);
    } finally {
      setEmailBusy(false);
    }
  }

  function toggleExclude(id: string) {
    setExcluded(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function handleAdminLogin(e: React.FormEvent) {
    e.preventDefault();
    setAdminAuthError("");
    const entered = adminPasswordInput.trim();
    try {
      const res = await fetch("/api/admin-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: entered }),
      });
      if (res.ok) {
        setIsAdmin(true);
        setActiveAdminPass(entered);
        setChangePassCurrent(entered);
        setAdminPasswordInput("");
        fetchSettings();
        refreshSchedulerStatus();
      } else {
        const data = await res.json().catch(() => ({}));
        setAdminAuthError(data.error || "Incorrect admin password.");
        if (res.status === 409) setAdminSetupNeeded(true);
      }
    } catch {
      setAdminAuthError("Failed to authenticate with backend.");
    }
  }

  async function saveAdminSettings(updated?: Partial<AppSettings>) {
    setSettingsStatus("Saving settings...");
    const payload: any = {
      ...(updated || settings),
      admin_password: activeAdminPass,
    };
    delete payload.keywords;
    delete payload.admin_password_set;
    if (smtpPassword) payload.smtp_pass = smtpPassword;

    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        setSettingsStatus("Settings saved successfully!");
        setSmtpPassword("");
        fetchSettings();
        setTimeout(() => setSettingsStatus(""), 3000);
      } else {
        setSettingsStatus(`Error: ${data.error || "Could not save"}`);
      }
    } catch (err: any) {
      setSettingsStatus(`Network error: ${err?.message}`);
    }
  }

  async function handleUpdateAdminPassword(e: React.FormEvent) {
    e.preventDefault();
    setPasswordChangeStatus("");
    setPasswordChangeError("");

    if (!changePassNew || changePassNew.trim().length < 8) {
      setPasswordChangeError("New password must be at least 8 characters long.");
      return;
    }
    if (changePassNew.trim() !== changePassConfirm.trim()) {
      setPasswordChangeError("New password and confirm password do not match.");
      return;
    }

    try {
      const res = await fetch("/api/change-admin-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: changePassCurrent || activeAdminPass,
          new_password: changePassNew.trim(),
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        const updatedPass = changePassNew.trim();
        setActiveAdminPass(updatedPass);
        setChangePassCurrent(updatedPass);
        setChangePassNew("");
        setChangePassConfirm("");
        setPasswordChangeStatus("Admin password updated successfully! Please save your new password.");
        setTimeout(() => setPasswordChangeStatus(""), 5000);
      } else {
        setPasswordChangeError(data.error || "Failed to update password.");
      }
    } catch (err: any) {
      setPasswordChangeError(`Network error: ${err?.message}`);
    }
  }

  function addEmailRecipient(e: React.FormEvent) {
    e.preventDefault();
    if (!newEmail.trim()) return;
    const email = newEmail.trim().toLowerCase();
    if (settings.email_recipients.includes(email)) return;
    const updated = {
      ...settings,
      email_recipients: [...settings.email_recipients, email],
    };
    setSettings(updated);
    setNewEmail("");
    saveAdminSettings(updated);
  }

  function removeEmailRecipient(emailToRemove: string) {
    const updated = {
      ...settings,
      email_recipients: settings.email_recipients.filter(e => e !== emailToRemove),
    };
    setSettings(updated);
    saveAdminSettings(updated);
  }

  function addPhoneRecipient(e: React.FormEvent) {
    e.preventDefault();
    if (!newPhone.trim()) return;
    const clean = newPhone.replace(/[^0-9+]/g, "").trim();
    if (settings.whatsapp_recipients.includes(clean)) return;
    const updated = {
      ...settings,
      whatsapp_recipients: [...settings.whatsapp_recipients, clean],
    };
    setSettings(updated);
    setNewPhone("");
    saveAdminSettings(updated);
  }

  function removePhoneRecipient(phoneToRemove: string) {
    const updated = {
      ...settings,
      whatsapp_recipients: settings.whatsapp_recipients.filter(p => p !== phoneToRemove),
    };
    setSettings(updated);
    saveAdminSettings(updated);
  }

  async function runSearch(e?: React.FormEvent) {
    if (e) e.preventDefault();
    const q = searchQuery.trim();
    if (q.length < 2) {
      setSearchInfo("Type at least 2 characters.");
      return;
    }
    setSearchBusy(true);
    setSearchInfo("");
    try {
      const params = new URLSearchParams({ q, paper: searchPaper });
      if (searchFrom) params.set("from", searchFrom);
      if (searchTo) params.set("to", searchTo);
      const res = await fetch(`/api/search?${params.toString()}`);
      const data = await res.json();
      setSearchResults(data.results || []);
      setSearchInfo(`${data.count || 0} page(s) found`);
    } catch (err: any) {
      setSearchInfo(`Search failed: ${err?.message}`);
    } finally {
      setSearchBusy(false);
    }
  }

  async function clipFromSearch(hit: any) {
    setClipBusyId(hit.id);
    setClipNote(`Clipping "${searchQuery.trim()}" from ${hit.paper_name} page ${hit.page_no} (${hit.date})... this takes about a minute.`);
    try {
      const res = await fetch("/api/search/clip", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        body: JSON.stringify({ date: hit.date, paper: hit.paper, page_no: hit.page_no, edition: hit.edition, query: searchQuery.trim() }),
      });
      const data = await res.json();
      if (!data.ok) {
        setClipNote(data.error || "Clipping failed.");
        return;
      }
      const items: ResultItem[] = (data.results || []).map((it: ResultItem) => ({ ...it, paper: it.paper || { name: hit.paper_name, slug: hit.paper } }));
      if (items.length === 0) {
        setClipNote("The page was read again but no story containing that text could be cut out. Open the page image instead.");
        return;
      }
      setClipBasket(prev => {
        const seen = new Set(prev.map(p => p.localImage || p.storyid));
        return [...prev, ...items.filter(it => !seen.has(it.localImage || it.storyid))];
      });
      setClipNote(`${items.length} clipping(s) added to the basket.`);
    } catch (err: any) {
      setClipNote(`Clipping failed: ${err?.message}`);
    } finally {
      setClipBusyId(null);
    }
  }

  async function basketPdf(sendMail: boolean) {
    if (clipBasket.length === 0) return;
    setClipNote(sendMail ? "Building PDF and sending e-mail..." : "Building PDF...");
    try {
      const dates = Array.from(new Set(clipBasket.map(c => c.page?.title || "")));
      void dates;
      const res = await fetch("/api/export-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        body: JSON.stringify({ date: searchTo || searchFrom || today, paper: "all", includeText: false, results: clipBasket, warning: `Search: ${searchQuery.trim()}` }),
      });
      const data = await res.json();
      if (!data.pdf) {
        setClipNote("PDF could not be built.");
        return;
      }
      if (!sendMail) {
        window.open(data.pdf, "_blank", "noopener,noreferrer");
        setClipNote("PDF ready.");
        return;
      }
      const mail = await fetch("/api/send-email", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        body: JSON.stringify({ date: searchTo || searchFrom || today, pdf: data.pdf, paper: "all", results: clipBasket }),
      });
      const md = await mail.json();
      setClipNote(md.ok ? `E-mail sent to ${md.sent_to.length} recipient(s).` : `E-mail failed: ${md.error}`);
    } catch (err: any) {
      setClipNote(`Failed: ${err?.message}`);
    }
  }

  async function testEmail() {
    setEmailTestBusy(true);
    setEmailTestResult("Connecting to the mail server...");
    try {
      const res = await fetch("/api/test-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ admin_password: activeAdminPass }),
      });
      const data = await res.json();
      setEmailTestResult(data.ok ? data.message : `Failed: ${data.error}${data.hint ? "\n" + data.hint : ""}`);
    } catch (err: any) {
      setEmailTestResult(`Failed: ${err?.message}`);
    } finally {
      setEmailTestBusy(false);
    }
  }

  async function handleAdminSetup(e: React.FormEvent) {
    e.preventDefault();
    setAdminAuthError("");
    if (setupPassword.length < 8) {
      setAdminAuthError("Password must be at least 8 characters.");
      return;
    }
    if (setupPassword !== setupConfirm) {
      setAdminAuthError("The two passwords do not match.");
      return;
    }
    const res = await fetch("/api/admin-setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: setupPassword }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      setAdminSetupNeeded(false);
      setAdminPasswordInput(setupPassword);
      setSetupPassword("");
      setSetupConfirm("");
      setAdminAuthError("Password created. Please unlock the portal with it.");
    } else {
      setAdminAuthError(data.error || "Could not create the password.");
    }
  }

  function refreshSchedulerStatus() {
    fetch("/api/scheduler/status")
      .then(res => res.json())
      .then(data => setSchedulerInfo(data))
      .catch(() => {});
  }

  useEffect(() => {
    if (!isAdmin) return;
    refreshSchedulerStatus();
    const id = window.setInterval(refreshSchedulerStatus, 15000);
    return () => clearInterval(id);
  }, [isAdmin]);

  async function runScanNow(sendEmail: boolean) {
    setRunNowStatus("Starting...");
    try {
      const res = await fetch("/api/scheduler/run-now", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ admin_password: activeAdminPass, date, send_email: sendEmail }),
      });
      const data = await res.json();
      setRunNowStatus(data.message || data.error || "Started");
      refreshSchedulerStatus();
    } catch (err: any) {
      setRunNowStatus(`Failed: ${err?.message}`);
    }
  }

  async function saveKeywords(next: KeywordGroups) {
    setKeywordGroups(next);
    setKeywordStatus("Saving...");
    try {
      const res = await fetch("/api/keywords", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ admin_password: activeAdminPass, keywords: next }),
      });
      const data = await res.json();
      if (data.ok) {
        setKeywordGroups({ ...EMPTY_KEYWORDS, ...data.keywords });
        if (Array.isArray(data.active_triggers)) setKeywords(data.active_triggers);
        setKeywordStatus("Keywords saved. They apply from the next scan.");
        setTimeout(() => setKeywordStatus(""), 4000);
      } else {
        setKeywordStatus(`Error: ${data.error || "could not save"}`);
      }
    } catch (err: any) {
      setKeywordStatus(`Network error: ${err?.message}`);
    }
  }

  function addKeyword(group: keyof Omit<KeywordGroups, "context_words_trigger">) {
    const value = (keywordDraft[group] || "").trim();
    if (!value) return;
    const list = keywordGroups[group] || [];
    if (list.some(k => k.toLowerCase() === value.toLowerCase())) return;
    setKeywordDraft({ ...keywordDraft, [group]: "" });
    saveKeywords({ ...keywordGroups, [group]: [...list, value] });
  }

  function removeKeyword(group: keyof Omit<KeywordGroups, "context_words_trigger">, value: string) {
    saveKeywords({ ...keywordGroups, [group]: (keywordGroups[group] || []).filter(k => k !== value) });
  }

  async function resetKeywords() {
    if (!window.confirm("Restore the default keyword lists? Your changes will be lost.")) return;
    const res = await fetch("/api/keywords/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ admin_password: activeAdminPass }),
    });
    const data = await res.json();
    if (data.ok) {
      setKeywordGroups({ ...EMPTY_KEYWORDS, ...data.keywords });
      setKeywordStatus("Default keywords restored.");
      setTimeout(() => setKeywordStatus(""), 4000);
    }
  }

  async function saveBranding() {
    setSettingsStatus("Saving...");
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ admin_password: activeAdminPass, branding: brandingDraft }),
    });
    const data = await res.json();
    if (data.ok) {
      setBranding({ ...DEFAULT_BRANDING, ...data.branding });
      setSettingsStatus("Report identity saved.");
      setTimeout(() => setSettingsStatus(""), 3000);
    } else {
      setSettingsStatus(`Error: ${data.error || "could not save"}`);
    }
  }

  return (
    <div className="csjmu-app-root">
      <header className="navbar-header">
        <div className="navbar-container">
          <div className="brand-badge" onClick={() => setActiveTab("scanner")}>
            <div className="csjmu-crest">
              <img src="/csjmu-logo-main.png" alt="CSJMU Logo" />
            </div>
            <div className="brand-text">
              <span className="uni-title">{branding.university}</span>
              <h1 className="system-title" lang="hi">{branding.app_name_hi} <span className="app-name-en">· {branding.app_name}</span></h1>
            </div>
          </div>

          <nav className="nav-menu">
            <button
              className={`nav-tab-btn ${activeTab === "scanner" ? "active" : ""}`}
              onClick={() => setActiveTab("scanner")}
            >
              <Search size={16} />
              <span>Scanner</span>
            </button>
            <button
              className={`nav-tab-btn ${activeTab === "search" ? "active" : ""}`}
              onClick={() => setActiveTab("search")}
            >
              <FileText size={16} />
              <span>Search</span>
            </button>
            <button
              className={`nav-tab-btn ${activeTab === "about" ? "active" : ""}`}
              onClick={() => setActiveTab("about")}
            >
              <BookOpen size={16} />
              <span>About</span>
            </button>
            <button
              className={`nav-tab-btn ${activeTab === "archive" ? "active" : ""}`}
              onClick={() => setActiveTab("archive")}
            >
              <History size={16} />
              <span>Archive</span>
            </button>
            <button
              className={`nav-tab-btn ${activeTab === "admin" ? "active" : ""}`}
              onClick={() => setActiveTab("admin")}
            >
              <Shield size={16} />
              <span>Admin Portal</span>
              {isAdmin && <span className="admin-dot" title="Authenticated Admin" />}
            </button>
          </nav>

          <div className="header-meta">
            <div className="live-edition-tag">
              <span className="pulse-indicator" />
              <span>Kanpur Editions</span>
            </div>
          </div>
        </div>
      </header>

      <main className="main-content-layout">
        {activeTab === "scanner" && (
          <div className="tab-pane scanner-view">
            <div className="dashboard-card control-panel">
              <div className="panel-row">
                <div className="controls-group">
                  <label className="date-input-container">
                    <Calendar size={18} className="gold-icon" />
                    <input
                      type="date"
                      value={date}
                      max={maxDate}
                      onChange={e => {
                        const nextDate = e.target.value;
                        setDate(nextDate);
                        if (nextDate > maxDate) {
                          showFutureDateWarning(nextDate);
                        } else {
                          setError("");
                        }
                      }}
                      disabled={busy}
                    />
                  </label>

                  <div className="newspaper-selector-tabs">
                    <button
                      type="button"
                      className={`paper-chip ${paper === "all" ? "active" : ""}`}
                      onClick={() => setPaper("all")}
                      disabled={busy}
                    >
                      All papers
                    </button>
                    <button
                      type="button"
                      className={`paper-chip ${paper === "jagran" ? "active" : ""}`}
                      onClick={() => setPaper("jagran")}
                      disabled={busy}
                    >
                      Dainik Jagran
                    </button>
                    <button
                      type="button"
                      className={`paper-chip ${paper === "hindustan" ? "active" : ""}`}
                      onClick={() => setPaper("hindustan")}
                      disabled={busy}
                    >
                      Hindustan
                    </button>
                    <button
                      type="button"
                      className={`paper-chip ${paper === "amar_ujala" ? "active" : ""}`}
                      onClick={() => setPaper("amar_ujala")}
                      disabled={busy}
                    >
                      Amar Ujala
                    </button>
                    <button
                      type="button"
                      className={`paper-chip ${paper === "amrit_vichar" ? "active" : ""}`}
                      onClick={() => setPaper("amrit_vichar")}
                      disabled={busy}
                    >
                      Amrit Vichar
                    </button>
                    <button
                      type="button"
                      className={`paper-chip ${paper === "inext" ? "active" : ""}`}
                      onClick={() => setPaper("inext")}
                      disabled={busy}
                    >
                      Inext
                    </button>
                    {extraPapers.map(p => (
                      <button
                        key={p.slug}
                        type="button"
                        className={`paper-chip ${paper === p.slug ? "active" : ""}`}
                        onClick={() => setPaper(p.slug)}
                        disabled={busy}
                        title="Added on the Newspapers page"
                      >
                        {p.name}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="actions-group">
                  <label className="text-toggle-btn">
                    <input
                      type="checkbox"
                      checked={includeText}
                      onChange={e => setIncludeText(e.target.checked)}
                    />
                    <span>Text In PDF</span>
                  </label>

                  <button
                    type="button"
                    className="action-btn outline-btn"
                    onClick={openEpaper}
                    title="Open live Kanpur E-Paper"
                  >
                    <ExternalLink size={16} />
                    <span>E-Paper</span>
                  </button>

                  <button
                    type="button"
                    className="action-btn outline-btn"
                    onClick={fullPdf}
                    disabled={pdfBusy || busy}
                    title="Download complete edition PDF"
                  >
                    {pdfBusy ? <Loader2 className="spin" size={16} /> : <FileDown size={16} />}
                    <span>Full PDF</span>
                  </button>

                  <button
                    type="button"
                    className="action-btn primary-scan-btn"
                    onClick={scanNews}
                    disabled={busy || pdfBusy}
                  >
                    {busy ? <Loader2 className="spin" size={18} /> : <Search size={18} />}
                    <span>{busy ? `Scanning... ${formatTime(scanElapsedMs)}` : scanElapsedMs > 0 ? `Done in ${formatTime(scanElapsedMs)}` : "Scan News"}</span>
                  </button>
                </div>
              </div>
            </div>

            {(status || error) && (
              <div className={`status-notification-card ${error ? "has-error" : ""}`}>
                <div className="status-label">
                  {busy ? <Loader2 className="spin gold-icon" size={18} /> : error ? <AlertCircle className="red-icon" size={18} /> : <CheckCircle2 className="gold-icon" size={18} />}
                  <span>Status:</span>
                </div>
                <div className="status-message">{error || status}</div>
              </div>
            )}

            <div className="results-toolbar-header">
              <div className="results-heading">
                <h2>Extracted News Clippings</h2>
                <span className="results-count-badge">{activeResults.length} Relevant Articles</span>
              </div>

              <div className="export-actions">
                <button
                  type="button"
                  className="action-btn email-send-btn"
                  onClick={sendEmailReport}
                  disabled={!activeResults.length || emailBusy}
                  title="Dispatch consolidated PDF to configured emails"
                >
                  {emailBusy ? <Loader2 className="spin" size={16} /> : <Mail size={16} />}
                  <span>Send Report via Email</span>
                </button>

                <button
                  type="button"
                  className="action-btn export-pdf-btn"
                  onClick={downloadPdf}
                  disabled={!activeResults.length}
                >
                  <FileText size={16} />
                  <span>Download PDF Report</span>
                </button>
              </div>
            </div>

            <div className="clippings-grid">
              {results.length === 0 && !busy && (
                <div className="empty-state-card">
                  <div className="empty-icon-circle">
                    <Search size={32} />
                  </div>
                  <h3>No Clippings Loaded Yet</h3>
                  <p>Select a date and click <strong>"Scan News"</strong> to automatically extract CSJMU stories from Kanpur editions.</p>
                </div>
              )}

              {results.map((item, index) => {
                const id = resultId(item, index);
                const isExcluded = excluded.has(id);
                const src = imageSrc(item);
                return (
                  <article className={`clipping-card ${isExcluded ? "card-excluded" : ""}`} key={`${id}-${index}`}>
                    <div className="card-top-meta">
                      <span className="newspaper-badge">{item.paper?.name || paperLabel(item.paper?.slug || paper)}</span>
                      <span className="keyword-tag">{item.matchedKeywords?.[0] || "CSJMU"}</span>
                    </div>

                    <div className="image-viewport-box">
                      {src ? (
                        <img src={src} alt={item.title || "CSJMU News Clipping"} loading="lazy" />
                      ) : (
                        <div className="placeholder-image">Image preview unavailable</div>
                      )}
                    </div>

                    <div className="page-coords-bar">
                      <span className="page-indicator">Page {item.page?.pageNo || "-"}</span>
                      <code className="coords-text">[{bboxText(item)}]</code>
                    </div>

                    <div className="snippet-body">
                      <h4>{item.title || "University News Item"}</h4>
                      <p>{item.snippet || item.text || "Detailed content extracted from the edition."}</p>
                    </div>

                    <div className="card-footer-actions">
                      <button
                        type="button"
                        className="toggle-include-btn"
                        onClick={() => toggleExclude(id)}
                      >
                        {isExcluded ? <Eye size={14} /> : <EyeOff size={14} />}
                        <span>{isExcluded ? "Include" : "Exclude"}</span>
                      </button>

                      {item.shareUrl && (
                        <a
                          href={item.shareUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="source-link"
                        >
                          <span>View Source</span>
                          <ExternalLink size={13} />
                        </a>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        )}

        {activeTab === "search" && (
          <div className="tab-pane search-view">
            <div className="dashboard-card" style={{ padding: "24px" }}>
              <div className="results-heading" style={{ marginBottom: "12px" }}>
                <h2>Search any news</h2>
                <p style={{ color: "#64748b", fontSize: "14px", marginTop: "4px" }}>
                  Searches the full text of every newspaper page the system has scanned (all topics, not only the University).
                  {coverage && coverage.pages > 0
                    ? ` Indexed: ${coverage.pages} pages from ${coverage.first_date} to ${coverage.last_date}.`
                    : " Pages are indexed from the first morning scan after this version was installed."}
                </p>
              </div>
              <form className="search-form" onSubmit={runSearch}>
                <input
                  type="text"
                  lang="hi"
                  className="search-input"
                  placeholder="Word or phrase, e.g. नैक, दीक्षांत समारोह, Kanpur Metro"
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                />
                <label className="search-field"><span>From</span><input type="date" value={searchFrom} max={maxDate} onChange={e => setSearchFrom(e.target.value)} /></label>
                <label className="search-field"><span>To</span><input type="date" value={searchTo} max={maxDate} onChange={e => setSearchTo(e.target.value)} /></label>
                <label className="search-field"><span>Newspaper</span>
                  <select value={searchPaper} onChange={e => setSearchPaper(e.target.value)}>
                    <option value="all">All</option>
                    <option value="jagran">Dainik Jagran</option>
                    <option value="hindustan">Hindustan</option>
                    <option value="amarujala">Amar Ujala</option>
                    <option value="amritvichar">Amrit Vichar</option>
                    <option value="inext">Inext</option>
                  </select>
                </label>
                <button type="submit" className="action-btn primary-scan-btn" disabled={searchBusy}>
                  {searchBusy ? <Loader2 className="spin" size={16} /> : <Search size={16} />}
                  <span>Search</span>
                </button>
              </form>
              {searchInfo && <div className="keyword-help" style={{ marginTop: "10px" }}>{searchInfo}</div>}
            </div>

            {clipBasket.length > 0 && (
              <div className="dashboard-card clip-basket">
                <div className="results-heading">
                  <h2>Clipping basket ({clipBasket.length})</h2>
                  <div className="run-now-row">
                    <button type="button" className="action-btn outline-btn" onClick={() => basketPdf(false)}><FileDown size={14} /><span>Download PDF</span></button>
                    <button type="button" className="action-btn primary-scan-btn" onClick={() => basketPdf(true)}><Mail size={14} /><span>E-mail PDF</span></button>
                    <button type="button" className="action-btn outline-btn" onClick={() => setClipBasket([])}><Trash2 size={14} /><span>Empty</span></button>
                  </div>
                </div>
                <div className="basket-grid">
                  {clipBasket.map((c, i) => (
                    <div className="basket-item" key={(c.localImage || c.storyid || "") + i}>
                      {imageSrc(c) && <img src={imageSrc(c)} alt="" />}
                      <div className="basket-meta">{c.paper?.name} • p{c.page?.pageNo}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {clipNote && <div className="status-notification-card"><div className="status-message">{clipNote}</div></div>}

            <div className="search-results">
              {searchResults.map(hit => (
                <div className="search-hit" key={hit.id}>
                  <div className="search-hit-head">
                    <span className="paper-chip active">{hit.paper_name}</span>
                    <span className="search-hit-meta">{hit.date} • Page {hit.page_no}{hit.edition && hit.edition !== "kanpur" ? ` • ${hit.edition}` : ""} • {hit.hits} match{hit.hits === 1 ? "" : "es"}</span>
                  </div>
                  <p className="search-snippet" lang="hi" dangerouslySetInnerHTML={{ __html: hit.snippet }} />
                  <div className="run-now-row">
                    {hit.image && (
                      <a className="action-btn outline-btn" href={hit.image} target="_blank" rel="noopener noreferrer" style={{ textDecoration: "none" }}>
                        <ExternalLink size={14} /><span>Open page</span>
                      </a>
                    )}
                    <button type="button" className="action-btn primary-scan-btn" disabled={clipBusyId !== null} onClick={() => clipFromSearch(hit)}>
                      {clipBusyId === hit.id ? <Loader2 className="spin" size={14} /> : <FileText size={14} />}<span>Clip this story</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "about" && (
          <div className="tab-pane about-view">
            <div className="about-hero-card">
              <div className="hero-crest">
                <img src="/csjmu-logo-main.png" alt="University crest" />
              </div>
              <div className="hero-details">
                <h2 lang="hi">{branding.app_name_hi} · {branding.app_name}</h2>
                <p className="hero-subtitle">
                  <strong>{branding.report_title}</strong> — the automated newspaper clipping service of the <strong>{branding.organisation}</strong>.
                  Every morning the Kanpur editions of Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar and Inext are scanned,
                  news about the University is clipped, compiled into a PDF and e-mailed to the configured recipients.
                </p>
              </div>
            </div>

            <div className="credits-section">
              <h3 className="section-title">
                <Award className="gold-icon" size={22} />
                <span>Prepared by</span>
              </h3>
              <div className="creators-grid">
                <div className="creator-card">
                  <div className="creator-avatar">CL</div>
                  <div className="creator-info">
                    <div className="creator-header">
                      <h4>{branding.organisation}</h4>
                    </div>
                    <span className="creator-role">{branding.university}</span>
                    <p>For corrections, additional recipients or new keywords, please contact the Central Library.</p>
                  </div>
                </div>
              </div>
            </div>

            <div className="about-features-grid">
              <div className="feature-box">
                <div className="feature-icon">
                  <Layers size={24} />
                </div>
                <h4>Five newspapers</h4>
                <p>
                  <strong>Dainik Jagran</strong>, <strong>Hindustan</strong> (Kanpur and Kanpur Smart), <strong>Amar Ujala</strong>, <strong>Amrit Vichar</strong> and <strong>Inext</strong>, Kanpur editions.
                </p>
              </div>

              <div className="feature-box">
                <div className="feature-icon">
                  <Sparkles size={24} />
                </div>
                <h4>Editable keywords</h4>
                <p>
                  University names, office holders and institutions to ignore are maintained by the administrator in the Admin tab, without any programming.
                </p>
              </div>

              <div className="feature-box">
                <div className="feature-icon">
                  <Clock size={24} />
                </div>
                <h4>Daily morning schedule</h4>
                <p>
                  Runs automatically every morning at the configured time (currently {settings.schedule_time} IST) and e-mails the consolidated report.
                </p>
              </div>

              <div className="feature-box">
                <div className="feature-icon">
                  <FileText size={24} />
                </div>
                <h4>Report archive</h4>
                <p>
                  Every day's PDF is kept on the server and can be downloaded again from the Archive tab.
                </p>
              </div>
            </div>
          </div>
        )}

        {activeTab === "admin" && (
          <div className="tab-pane admin-view">
            {!isAdmin ? (
              <div className="admin-login-card">
                <div className="lock-icon-circle">
                  <Lock size={32} />
                </div>
                {adminSetupNeeded ? (
                  <>
                    <h3>Create the administrator password</h3>
                    <p>No administrator password exists yet. Create one now (at least 8 characters). This can only be done from the server computer itself.</p>
                    <form onSubmit={handleAdminSetup} className="admin-login-form">
                      <input type="password" placeholder="New password" value={setupPassword} onChange={e => setSetupPassword(e.target.value)} required />
                      <input type="password" placeholder="Repeat password" value={setupConfirm} onChange={e => setSetupConfirm(e.target.value)} required />
                      {adminAuthError && <div className="auth-error-msg">{adminAuthError}</div>}
                      <button type="submit" className="action-btn primary-scan-btn">
                        <Key size={16} />
                        <span>Create password</span>
                      </button>
                    </form>
                  </>
                ) : (
                  <>
                    <h3>Administrator login</h3>
                    <p>Enter the administrator password to manage recipients, keywords, e-mail settings and the daily schedule.</p>
                    <form onSubmit={handleAdminLogin} className="admin-login-form">
                      <input
                        type="password"
                        placeholder="Administrator password"
                        value={adminPasswordInput}
                        onChange={e => setAdminPasswordInput(e.target.value)}
                        required
                      />
                      {adminAuthError && <div className="auth-error-msg">{adminAuthError}</div>}
                      <button type="submit" className="action-btn primary-scan-btn">
                        <Unlock size={16} />
                        <span>Unlock</span>
                      </button>
                    </form>
                  </>
                )}
              </div>
            ) : (
              <div className="admin-dashboard-container">
                <div className="admin-header-row">
                  <div>
                    <h3>Administration</h3>
                    <p>Recipients, keywords, report identity, e-mail gateway and the daily schedule.</p>
                  </div>
                  <button
                    type="button"
                    className="action-btn outline-btn"
                    onClick={() => setIsAdmin(false)}
                  >
                    <LogOut size={16} />
                    <span>Lock Portal</span>
                  </button>
                </div>

                {settingsStatus && (
                  <div className="settings-status-banner">
                    <CheckCircle2 size={16} />
                    <span>{settingsStatus}</span>
                  </div>
                )}

                <div className="admin-sections-grid">
                  <div className="admin-card">
                    <div className="card-title-bar">
                      <Mail className="gold-icon" size={20} />
                      <h4>Report recipients (e-mail)</h4>
                    </div>
                    <p className="card-desc">The daily PDF is sent to these addresses.</p>

                    <form onSubmit={addEmailRecipient} className="recipient-input-form">
                      <input
                        type="email"
                        placeholder="recipient@csjmu.ac.in"
                        value={newEmail}
                        onChange={e => setNewEmail(e.target.value)}
                      />
                      <button type="submit" className="action-btn primary-scan-btn">
                        <Plus size={16} />
                        <span>Add</span>
                      </button>
                    </form>

                    <div className="recipients-list">
                      {settings.email_recipients.length === 0 ? (
                        <div className="no-recipients">No emails registered yet.</div>
                      ) : (
                        settings.email_recipients.map(e => (
                          <div className="recipient-row" key={e}>
                            <span>{e}</span>
                            <button
                              type="button"
                              className="delete-item-btn"
                              onClick={() => removeEmailRecipient(e)}
                              title="Remove email"
                            >
                              <Trash2 size={14} />
                            </button>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="admin-card">
                    <div className="card-title-bar">
                      <Phone className="gold-icon" size={20} />
                      <h4>Subscribed WhatsApp Numbers</h4>
                    </div>
                    <p className="card-desc">WhatsApp numbers receiving automated daily alerts (with country code, e.g. 919876543210).</p>

                    <form onSubmit={addPhoneRecipient} className="recipient-input-form">
                      <input
                        type="tel"
                        placeholder="919876543210"
                        value={newPhone}
                        onChange={e => setNewPhone(e.target.value)}
                      />
                      <button type="submit" className="action-btn primary-scan-btn">
                        <Plus size={16} />
                        <span>Add</span>
                      </button>
                    </form>

                    <div className="recipients-list">
                      {settings.whatsapp_recipients.length === 0 ? (
                        <div className="no-recipients">No WhatsApp numbers registered yet.</div>
                      ) : (
                        settings.whatsapp_recipients.map(p => (
                          <div className="recipient-row" key={p}>
                            <span>+{p}</span>
                            <button
                              type="button"
                              className="delete-item-btn"
                              onClick={() => removePhoneRecipient(p)}
                              title="Remove number"
                            >
                              <Trash2 size={14} />
                            </button>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="admin-card admin-card-wide">
                    <div className="card-title-bar">
                      <Search className="gold-icon" size={20} />
                      <h4>Keyword Manager</h4>
                    </div>
                    <p className="card-desc">
                      These lists decide which stories are reported. Add or remove entries at any time; changes apply from the next scan.
                      When an office holder changes, update the <strong>People</strong> list.
                    </p>
                    {keywordStatus && (
                      <div className="settings-status-banner" style={{ marginBottom: "12px" }}>
                        <CheckCircle2 size={16} />
                        <span>{keywordStatus}</span>
                      </div>
                    )}
                    <div className="keyword-groups-grid">
                      {KEYWORD_GROUP_META.map(meta => (
                        <div className="keyword-group" key={meta.key}>
                          <h5>{meta.title}</h5>
                          <p className="keyword-help">{meta.help}</p>
                          <form
                            className="recipient-input-form"
                            onSubmit={e => {
                              e.preventDefault();
                              addKeyword(meta.key);
                            }}
                          >
                            <input
                              type="text"
                              lang="hi"
                              placeholder={meta.placeholder}
                              value={keywordDraft[meta.key] || ""}
                              onChange={e => setKeywordDraft({ ...keywordDraft, [meta.key]: e.target.value })}
                            />
                            <button type="submit" className="action-btn primary-scan-btn">
                              <Plus size={16} />
                              <span>Add</span>
                            </button>
                          </form>
                          <div className="keyword-chips">
                            {(keywordGroups[meta.key] || []).length === 0 ? (
                              <div className="no-recipients">Empty</div>
                            ) : (
                              (keywordGroups[meta.key] || []).map(k => (
                                <span className="keyword-chip" key={k} lang="hi">
                                  {k}
                                  <button type="button" title="Remove" onClick={() => removeKeyword(meta.key, k)}>
                                    <Trash2 size={12} />
                                  </button>
                                </span>
                              ))
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                    <div className="keyword-footer-row">
                      <label className="toggle-label">
                        <input
                          type="checkbox"
                          checked={!!keywordGroups.context_words_trigger}
                          onChange={e => saveKeywords({ ...keywordGroups, context_words_trigger: e.target.checked })}
                        />
                        <span>Also examine stories that contain only context words (slower, more false hits)</span>
                      </label>
                      <button type="button" className="action-btn outline-btn" onClick={resetKeywords}>
                        <RefreshCw size={14} />
                        <span>Restore defaults</span>
                      </button>
                    </div>
                  </div>

                  <div className="admin-card">
                    <div className="card-title-bar">
                      <FileText className="gold-icon" size={20} />
                      <h4>Report identity</h4>
                    </div>
                    <p className="card-desc">The application name, "Prepared by" line and titles shown on the dashboard, the PDF cover and footers, and in the e-mail.</p>
                    <div className="form-fields-grid">
                      <label className="config-field">
                        <span>Application name (Hindi):</span>
                        <input type="text" lang="hi" value={brandingDraft.app_name_hi} onChange={e => setBrandingDraft({ ...brandingDraft, app_name_hi: e.target.value })} />
                      </label>
                      <label className="config-field">
                        <span>Application name (English):</span>
                        <input type="text" value={brandingDraft.app_name} onChange={e => setBrandingDraft({ ...brandingDraft, app_name: e.target.value })} />
                      </label>
                      <label className="config-field full-width">
                        <span>Prepared by:</span>
                        <input type="text" value={brandingDraft.organisation} onChange={e => setBrandingDraft({ ...brandingDraft, organisation: e.target.value })} />
                      </label>
                      <label className="config-field full-width">
                        <span>University name:</span>
                        <input type="text" value={brandingDraft.university} onChange={e => setBrandingDraft({ ...brandingDraft, university: e.target.value })} />
                      </label>
                      <label className="config-field">
                        <span>Report title:</span>
                        <input type="text" value={brandingDraft.report_title} onChange={e => setBrandingDraft({ ...brandingDraft, report_title: e.target.value })} />
                      </label>
                      <label className="config-field">
                        <span>E-mail sender name:</span>
                        <input type="text" value={brandingDraft.sender_name} onChange={e => setBrandingDraft({ ...brandingDraft, sender_name: e.target.value })} />
                      </label>
                    </div>
                    <button type="button" className="action-btn primary-scan-btn save-smtp-btn" onClick={saveBranding}>
                      <RefreshCw size={15} />
                      <span>Save identity</span>
                    </button>
                  </div>

                  <div className="admin-card">
                    <div className="card-title-bar">
                      <Clock className="gold-icon" size={20} />
                      <h4>Daily schedule & status</h4>
                    </div>
                    <p className="card-desc">
                      The scan runs once per day inside the server, at the time below (IST). A day that has already run is never e-mailed twice.
                    </p>
                    <div className="form-fields-grid">
                      <label className="config-field">
                        <span>Run every day at:</span>
                        <input
                          type="time"
                          value={settings.schedule_time}
                          onChange={e => setSettings({ ...settings, schedule_time: e.target.value })}
                        />
                      </label>
                      <label className="config-field">
                        <span>Keep page images (days):</span>
                        <input type="number" min={0} value={settings.pages_keep_days ?? 365} onChange={e => setSettings({ ...settings, pages_keep_days: Number(e.target.value) })} />
                      </label>
                      <label className="config-field">
                        <span>Hindustan editions:</span>
                        <select value={settings.scan_editions || "all"} onChange={e => setSettings({ ...settings, scan_editions: e.target.value })}>
                          <option value="all">Kanpur + Kanpur Smart</option>
                          <option value="kanpur">Kanpur only</option>
                          <option value="kanpur-smart">Kanpur Smart only</option>
                        </select>
                      </label>
                    </div>
                    <button type="button" className="action-btn primary-scan-btn save-smtp-btn" onClick={() => saveAdminSettings()}>
                      <RefreshCw size={15} />
                      <span>Save schedule</span>
                    </button>
                    {schedulerInfo && (
                      <div className="scheduler-status-box">
                        <div><strong>Server time:</strong> {String(schedulerInfo.now_ist || "").replace("T", " ").slice(0, 19)} IST</div>
                        <div><strong>Today's run:</strong>{" "}
                          {schedulerInfo.running
                            ? `running since ${String(schedulerInfo.started_at || "").slice(11, 19)}`
                            : schedulerInfo.today
                              ? `${schedulerInfo.today.status} (${schedulerInfo.today.total ?? 0} clippings, e-mail ${schedulerInfo.today.email_sent ? "sent" : "not sent"})`
                              : "not yet run"}
                        </div>
                        {schedulerInfo.today?.error && <div className="auth-error-msg" style={{ textAlign: "left" }}>Last error: {schedulerInfo.today.error}</div>}
                        <div className="run-now-row">
                          <button type="button" className="action-btn outline-btn" disabled={schedulerInfo.running} onClick={() => runScanNow(false)}>
                            <Search size={14} /><span>Scan {date} now (no e-mail)</span>
                          </button>
                          <button type="button" className="action-btn primary-scan-btn" disabled={schedulerInfo.running} onClick={() => runScanNow(true)}>
                            <Send size={14} /><span>Scan {date} and e-mail</span>
                          </button>
                        </div>
                        {runNowStatus && <div className="keyword-help">{runNowStatus}</div>}
                      </div>
                    )}
                  </div>

                  <div className="admin-card">
                    <div className="card-title-bar">
                      <Send className="gold-icon" size={20} />
                      <h4>E-mail gateway (SMTP)</h4>
                    </div>
                    <div className="form-fields-grid">
                      <label className="config-field">
                        <span>SMTP Server:</span>
                        <input
                          type="text"
                          value={settings.smtp_server}
                          onChange={e => setSettings({ ...settings, smtp_server: e.target.value })}
                        />
                      </label>
                      <label className="config-field">
                        <span>Port:</span>
                        <input
                          type="number"
                          value={settings.smtp_port}
                          onChange={e => setSettings({ ...settings, smtp_port: Number(e.target.value) })}
                        />
                      </label>
                      <label className="config-field full-width">
                        <span>Sender e-mail (e.g. library@csjmu.ac.in):</span>
                        <input
                          type="email"
                          value={settings.smtp_user}
                          onChange={e => setSettings({ ...settings, smtp_user: e.target.value })}
                        />
                      </label>
                      <label className="config-field full-width">
                        <span>App password (never shown again after saving):</span>
                        <input
                          type="password"
                          placeholder="•••••••• (Enter new password to update)"
                          value={smtpPassword}
                          onChange={e => setSmtpPassword(e.target.value)}
                        />
                      </label>
                    </div>
                    <button
                      type="button"
                      className="action-btn primary-scan-btn save-smtp-btn"
                      onClick={() => saveAdminSettings()}
                    >
                      <RefreshCw size={15} />
                      <span>Save e-mail settings</span>
                    </button>
                    <button type="button" className="action-btn outline-btn" style={{ marginTop: "8px" }} onClick={testEmail} disabled={emailTestBusy}>
                      {emailTestBusy ? <Loader2 className="spin" size={15} /> : <Send size={15} />}
                      <span>Send test e-mail to the sender address</span>
                    </button>
                    {emailTestResult && <div className="keyword-help" style={{ marginTop: "8px", whiteSpace: "pre-wrap" }}>{emailTestResult}</div>}
                  </div>

                  <div className="admin-card">
                    <div className="card-title-bar">
                      <Key className="gold-icon" size={20} />
                      <h4>Administrator password</h4>
                    </div>
                    <p className="card-desc">Change the administrator password used to unlock and manage this portal.</p>

                    {passwordChangeStatus && (
                      <div className="settings-status-banner" style={{ marginBottom: "12px" }}>
                        <CheckCircle2 size={16} />
                        <span>{passwordChangeStatus}</span>
                      </div>
                    )}
                    {passwordChangeError && (
                      <div className="auth-error-msg" style={{ marginBottom: "12px", textAlign: "left" }}>
                        <AlertCircle size={14} style={{ display: "inline", verticalAlign: "middle", marginRight: "4px" }} />
                        <span>{passwordChangeError}</span>
                      </div>
                    )}

                    <form onSubmit={handleUpdateAdminPassword} className="form-fields-grid">
                      <label className="config-field full-width">
                        <span>Current Admin Password:</span>
                        <input
                          type="password"
                          placeholder="Current password"
                          value={changePassCurrent}
                          onChange={e => setChangePassCurrent(e.target.value)}
                          required
                        />
                      </label>
                      <label className="config-field">
                        <span>New Password:</span>
                        <input
                          type="password"
                          placeholder="At least 8 characters"
                          value={changePassNew}
                          onChange={e => setChangePassNew(e.target.value)}
                          required
                        />
                      </label>
                      <label className="config-field">
                        <span>Confirm New Password:</span>
                        <input
                          type="password"
                          placeholder="Re-enter new password"
                          value={changePassConfirm}
                          onChange={e => setChangePassConfirm(e.target.value)}
                          required
                        />
                      </label>
                      <div style={{ gridColumn: "1 / -1", marginTop: "6px" }}>
                        <button
                          type="submit"
                          className="action-btn primary-scan-btn save-smtp-btn"
                        >
                          <Key size={15} />
                          <span>Update Admin Password</span>
                        </button>
                      </div>
                    </form>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
        {activeTab === "archive" && (
          <div className="tab-pane archive-view">
            <div className="dashboard-card" style={{ padding: '24px' }}>
              <div className="results-heading" style={{ marginBottom: '24px' }}>
                <h2>Historical Reports Archive</h2>
                <p style={{ color: '#94a3b8', fontSize: '14px', marginTop: '4px' }}>Download past generated PDF reports from the database.</p>
              </div>

              {archiveBusy ? (
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center', color: '#94a3b8' }}>
                  <Loader2 className="spin" size={18} />
                  <span>Loading history...</span>
                </div>
              ) : archiveError ? (
                <div className="status-notification-card has-error">
                  <AlertCircle className="red-icon" size={18} />
                  <span className="status-message">{archiveError}</span>
                </div>
              ) : archiveReports.length === 0 ? (
                <div className="empty-state-card" style={{ padding: '40px' }}>
                  <History size={32} style={{ opacity: 0.5, marginBottom: '16px' }} />
                  <h3>No Archived Reports</h3>
                  <p>Daily scans that generate a PDF will appear here automatically.</p>
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  {archiveReports.map((report, idx) => (
                    <div key={idx} className="archive-row">
                      <div>
                        <h4 style={{ margin: '0 0 4px', fontSize: '16px', fontWeight: 600 }}>Report: {report.report_date}</h4>
                        <div style={{ display: 'flex', gap: '16px', fontSize: '13px', color: '#94a3b8' }}>
                          <span>Total Articles: {report.total_articles}</span>
                          <span style={{ display: 'flex', gap: '8px' }}>
                            <span title="Dainik Jagran">DJ: {report.jagran_count}</span>
                            <span title="Hindustan">HN: {report.hindustan_count}</span>
                            <span title="Amar Ujala">AU: {report.amarujala_count}</span>
                            <span title="Amrit Vichar">AV: {report.amritvichar_count}</span>
                            <span title="Inext">IN: {report.inext_count ?? 0}</span>
                          </span>
                        </div>
                      </div>
                      <div className="archive-fullpapers">
                        <span>Full paper:</span>
                        {Object.keys(archiveDays[report.report_date] || {}).length === 0 ? (
                          <em>not stored for this date</em>
                        ) : (
                          Object.keys(archiveDays[report.report_date]).map(p => (
                            <a key={p} className="paper-chip" href={`/api/archive/full-paper?date=${report.report_date}&paper=${p}`} target="_blank" rel="noopener noreferrer">
                              {paperLabel(p === "amarujala" ? "amar_ujala" : p === "amritvichar" ? "amrit_vichar" : p)}
                            </a>
                          ))
                        )}
                      </div>
                      <a 
                        href={`/api/reports/download?date=${report.report_date}&filename=${report.pdf_filename}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="action-btn outline-btn"
                        style={{ textDecoration: 'none' }}
                      >
                        <Download size={16} />
                        <span>Download PDF</span>
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      <footer className="csjmu-footer">
        <div className="footer-container">
          <div className="tribute-highlight-banner">
            <Sparkles className="gold-icon-sparkle" size={20} />
            <span className="tribute-lead" lang="hi">{branding.app_name_hi} · {branding.app_name}</span>
            <span className="creator-names-highlight">Prepared by {branding.organisation}</span>
          </div>
          <div className="footer-subtext">
            <span>© {new Date().getFullYear()} {branding.university} • Kanpur editions: Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar, Inext</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
