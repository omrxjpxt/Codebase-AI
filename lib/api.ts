export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const PUBLIC_AUTH_ROUTES = [
  "/",
  "/login",
  "/signup",
  "/docs",
  "/privacy",
  "/terms",
  "/forgot-password",
  "/verify-email",
  "/auth/link-account",
];

export class ApiError extends Error {
  status?: number;
  isNetworkError: boolean;
  constructor(message: string, status?: number, isNetworkError = false) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.isNetworkError = isNetworkError;
  }
}

export interface FetchApiOptions extends RequestInit {
  silent?: boolean;
}

export function getUtf8ByteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

export function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
  return match && match[1] ? decodeURIComponent(match[1]) : null;
}

export function clearLegacyAuthToken(): void {
  if (typeof window !== "undefined") {
    try {
      localStorage.removeItem("token");
    } catch {
      // Ignore storage access errors
    }
  }
}

export function isPublicAuthRoute(pathname: string): boolean {
  return PUBLIC_AUTH_ROUTES.includes(pathname) || pathname.startsWith("/auth/");
}

export function getAuthHeaders(
  extraHeaders: Record<string, string> = {},
  includeContentTypeJson = true
): Record<string, string> {
  const headers: Record<string, string> = {
    ...extraHeaders,
  };

  const csrfToken = getCsrfToken();
  if (csrfToken) {
    headers["X-CSRF-Token"] = csrfToken;
  }

  if (!headers["X-Request-ID"]) {
    headers["X-Request-ID"] =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `req_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
  }

  if (includeContentTypeJson && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  return headers;
}

export interface User {
  id: string;
  email: string;
  name?: string | null;
  is_verified?: boolean;
  is_superuser?: boolean;
  auth_provider?: string;
  has_github_token?: boolean;
  created_at: string;
}

export interface RegisterResponse extends User {
  verification_required: boolean;
  message: string;
}

export interface BudgetBucket {
  spent_usd: number;
  budget_usd: number;
  remaining_usd: number;
  usage_percent: number;
}

export interface BudgetSummary {
  daily?: BudgetBucket;
  monthly?: BudgetBucket;
  user_daily?: BudgetBucket;
  uncertain_reservations?: {
    count: number;
    retained_cost_usd: number;
    policy: string;
  };
  kill_switch_active?: boolean;
  kill_switch_status?: string;
  alert_tier?: string;
  disclaimer?: string;
}

export interface BudgetPricing {
  provider: string;
  active_models: {
    chat: string;
    embedding: string;
  };
  pricing: Record<
    string,
    {
      input_cost_per_million_usd: number;
      output_cost_per_million_usd: number;
      pricing_version?: string;
      currency: string;
    }
  >;
  limits: {
    daily_budget_usd: number;
    monthly_budget_usd: number;
    user_daily_budget_usd: number;
    max_request_cost_usd: number;
    max_free_reindex_chunks: number;
    max_indexing_chunks_per_run: number;
  };
}

export interface Repository {
  id: string;
  user_id: string;
  name: string;
  status: string; // "pending", "processing", "ingested", "completed", "indexing", "partially_indexed", "indexed", "failed"
  error_message?: string;
  indexing_limit?: number;
  skipped_text_files?: number;
  summary?: string | null;
  upload_date: string;
  github_url: string | null;
  commit_sha?: string | null;
  file_count?: number;
  chunk_count?: number;
  indexed_chunk_count?: number;
  is_indexed?: boolean;
}

export interface RepositoryDetail extends Repository {
  kill_switch_active?: boolean;
  file_count: number;
  chunk_count: number;
  indexed_chunk_count?: number;
  is_indexed?: boolean;
  languages: string[];
}

export interface File {
  id: string;
  repository_id: string;
  path: string;
  language: string;
  size: number;
}

export interface Chunk {
  id: string;
  repository_id: string;
  file_id: string;
  content: string;
  metadata_: any;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  chat_session_id?: string;
  role: "user" | "assistant";
  content: string;
  sources?: any[] | null;
  created_at?: string;
}

export interface ChatSession {
  id: string;
  user_id: string;
  repository_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface SearchResults {
  repositories: Array<{ id: string; name: string; type: string }>;
  files: Array<{ id: string; path: string; repository_id: string; repository_name: string; type: string }>;
  chunks: Array<{ id: string; content_preview: string; path: string; repository_id: string; repository_name: string; type: string }>;
  chats: Array<{ id: string; title: string; repository_id: string; repository_name: string; type: string }>;
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[];
}

export interface ChatMessageType {
  pending?: boolean;
  error?: string;
  retryQuestion?: string;
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  sections?: { title: string; content?: string; items?: string[] }[];
  sources?: any[];
}

export async function fetchApi(endpoint: string, options: FetchApiOptions = {}) {
  const { silent = false, ...fetchOptions } = options;
  const headers = getAuthHeaders(
    (fetchOptions.headers as Record<string, string>) || {},
    !(fetchOptions.body instanceof FormData) && !(fetchOptions.body instanceof URLSearchParams)
  );

  try {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...fetchOptions,
      headers,
      credentials: "include",
    });

    if (!response.ok) {
      if (response.status === 401 && !silent) {
        if (typeof window !== "undefined" && !isPublicAuthRoute(window.location.pathname)) {
          clearLegacyAuthToken();
          window.location.replace("/login");
        }
      }

      const errorData = await response.json().catch(() => ({}));
      // A legacy import server may return database errors containing full source.
      // Only pass recognized diagnostics to the import modal or console.
      if (["/repositories/upload", "/repositories/github-import", "/repositories/import-commit"].includes(endpoint)) {
        const detail = typeof errorData.detail === "string" ? errorData.detail : "";
        const limit = /^(?:Archive contains [0-9]+ files\. Maximum is [0-9]+\.|Archive exceeds the [0-9]+ MB (?:expanded size|upload) limit\.|File too large\. Maximum size is [0-9]+ MB\.)$/;
        let message = "Import failed. Check the repository URL or ZIP and try again.";
        if (response.status === 413) {
          message = limit.test(detail) ? detail : "Archive exceeds a safety limit. Upload a smaller ZIP.";
        } else if (response.status === 502) {
          message = "GitHub download failed. Check the repository, commit and access, then retry.";
        } else if (response.status === 400 && detail.startsWith("No supported code files")) {
          message = "No supported files found. Include UTF-8 source without NUL bytes.";
        } else if (response.status === 400 && detail.startsWith("Invalid or corrupted ZIP")) {
          message = "Invalid ZIP archive. Create a new ZIP and retry.";
        }
        throw new ApiError(message, response.status);
      }
      const detailStr = errorData.detail
        ? typeof errorData.detail === "string"
          ? errorData.detail
          : JSON.stringify(errorData.detail)
        : `API Error: ${response.status}`;
      throw new ApiError(detailStr, response.status);
    }

    if (response.status === 204) {
      return null;
    }

    return await response.json();
  } catch (error: any) {
    if (error instanceof TypeError) {
      // Network/connection failure: wrap cleanly and never trigger Next.js console.error overlay
      throw new ApiError("Cannot connect to server. Please ensure the backend is running.", 0, true);
    }
    if (!silent && !(error instanceof ApiError && (error.status === 401 || error.isNetworkError))) {
      console.error("API request failed", error instanceof ApiError ? error.status : "unknown");
    }
    throw error;
  }
}

export async function probeAuthMe(): Promise<User | null> {
  clearLegacyAuthToken();
  try {
    return await fetchApi("/auth/me", { silent: true });
  } catch (error: any) {
    if (error instanceof ApiError && error.status === 401) {
      return null;
    }
    throw error;
  }
}

export async function registerUser(payload: {
  email: string;
  password: string;
  name?: string;
}): Promise<RegisterResponse> {
  return await fetchApi("/auth/register", {
    method: "POST",
    silent: true,
    body: JSON.stringify(payload),
  });
}

export async function loginUser(payload: {
  email: string;
  password: string;
  remember_me?: boolean;
}): Promise<{ access_token?: string; token_type?: string }> {
  clearLegacyAuthToken();
  const formData = new URLSearchParams();
  formData.append("username", payload.email);
  formData.append("password", payload.password);
  if (payload.remember_me !== undefined) {
    formData.append("remember_me", payload.remember_me ? "true" : "false");
  }

  return await fetchApi("/auth/login", {
    method: "POST",
    silent: true,
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: formData,
  });
}

export async function logoutUser(): Promise<void> {
  try {
    await fetchApi("/auth/logout", { method: "POST", silent: true });
  } finally {
    clearLegacyAuthToken();
  }
}

export async function verifyEmail(token: string): Promise<{ message?: string; detail?: string }> {
  return await fetchApi("/auth/verify-email", {
    method: "POST",
    silent: true,
    body: JSON.stringify({ token }),
  });
}

export async function resendVerification(email: string): Promise<{ message?: string; detail?: string }> {
  return await fetchApi("/auth/resend-verification", {
    method: "POST",
    silent: true,
    body: JSON.stringify({ email }),
  });
}

export async function forgotPassword(email: string): Promise<{ message?: string; detail?: string }> {
  return await fetchApi("/auth/forgot-password", {
    method: "POST",
    silent: true,
    body: JSON.stringify({ email }),
  });
}

export async function resetPassword(
  token: string,
  newPassword: string
): Promise<{ message?: string; detail?: string }> {
  return await fetchApi("/auth/reset-password", {
    method: "POST",
    silent: true,
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export async function updateUserProfile(payload: { name: string }): Promise<User> {
  return await fetchApi("/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function changePassword(
  currentPassword: string,
  newPassword: string
): Promise<{ message?: string; detail?: string }> {
  return await fetchApi("/auth/change-password", {
    method: "POST",
    silent: true,
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
}

export async function getChallengeStatus(): Promise<{ status: string; email: string }> {
  return await fetchApi("/auth/challenge-status", {
    method: "GET",
    silent: true,
  });
}

export async function confirmAccountLink(
  password: string,
  challengeToken?: string
): Promise<{ access_token?: string; token_type?: string }> {
  clearLegacyAuthToken();
  return await fetchApi("/auth/confirm-link", {
    method: "POST",
    silent: true,
    body: JSON.stringify({
      password,
      ...(challengeToken ? { challenge_token: challengeToken } : {}),
    }),
  });
}

export async function getGithubTokenStatus(): Promise<{ configured: boolean; has_token?: boolean }> {
  return await fetchApi("/auth/github-token", { method: "GET", silent: true });
}

export async function saveGithubToken(
  token: string
): Promise<{ message: string; has_token: boolean; configured?: boolean }> {
  return await fetchApi("/auth/github-token", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
}

export async function deleteGithubToken(): Promise<{ message?: string; configured?: boolean; has_token?: boolean }> {
  return await fetchApi("/auth/github-token", {
    method: "DELETE",
  });
}

export async function getBudgetSummary(): Promise<BudgetSummary> {
  return await fetchApi("/budget/summary", { method: "GET", silent: true });
}

export async function getBudgetPricing(): Promise<BudgetPricing> {
  return await fetchApi("/budget/pricing", { method: "GET", silent: true });
}

export async function askRepositoryQuestion(id: string, question: string): Promise<{ answer: string; sources?: any[] }> {
  return await fetchApi(`/repositories/${id}/ask`, {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}

export async function getRepository(id: string): Promise<RepositoryDetail> {
  return await fetchApi(`/repositories/${id}`);
}

export async function reindexRepository(id: string, confirm = false): Promise<Repository> {
  const query = confirm ? "?confirm=true" : "";
  return await fetchApi(`/repositories/${id}/reindex${query}`, {
    method: "POST",
  });
}

export async function generateRepositorySummary(id: string): Promise<Repository> {
  return await fetchApi(`/repositories/${id}/generate-summary`, {
    method: "POST",
  });
}

export async function importGithubRepository(
  githubUrl: string,
  githubToken?: string
): Promise<Repository> {
  const headers: Record<string, string> = {};
  if (githubToken) {
    headers["X-GitHub-Token"] = githubToken;
  }
  return await fetchApi("/repositories/github-import", {
    method: "POST",
    headers,
    body: JSON.stringify({ github_url: githubUrl }),
  });
}

export async function importRepositoryAtCommit(
  payload: { github_url: string; commit_sha: string; name?: string },
  githubToken?: string
): Promise<Repository> {
  const headers: Record<string, string> = {};
  if (githubToken) {
    headers["X-GitHub-Token"] = githubToken;
  }
  return await fetchApi("/repositories/import-commit", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function createChatSession(repositoryId: string, title: string = "New Chat"): Promise<ChatSession> {
  return await fetchApi(`/repositories/${repositoryId}/chat-sessions`, {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export async function getChatSessions(repositoryId: string): Promise<ChatSession[]> {
  return await fetchApi(`/repositories/${repositoryId}/chat-sessions`);
}

export interface ChatSessionWithRepo extends ChatSession {
  repository_name: string;
  last_message_preview?: string | null;
}

export async function getAllChatSessions(): Promise<ChatSessionWithRepo[]> {
  return await fetchApi(`/chat-sessions`);
}

export async function getChatSessionDetail(sessionId: string): Promise<ChatSessionDetail> {
  return await fetchApi(`/repositories/chat-sessions/${sessionId}`);
}

export async function updateChatSession(sessionId: string, title: string): Promise<ChatSession> {
  return await fetchApi(`/repositories/chat-sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export async function deleteChatSession(sessionId: string): Promise<void> {
  await fetchApi(`/repositories/chat-sessions/${sessionId}`, {
    method: "DELETE",
  });
}

export async function globalSearch(query: string): Promise<SearchResults> {
  return fetchApi(`/search?q=${encodeURIComponent(query)}`);
}

export interface DirectDependent {
  path: string;
  file_id?: string;
  line_number: number;
  imported_symbols: string[];
  is_type_only: boolean;
  is_dynamic: boolean;
  references: Record<string, number[]>;
}

export interface TransitiveDependent {
  path: string;
  file_id?: string;
  depth: number;
  dependency_path: string[];
  via: string;
  imported_symbols: string[];
  line_number?: number;
}

export interface ImpactTarget {
  path: string;
  file_id: string;
  symbol?: string | null;
  language: string;
  exported_symbols: string[];
}

export interface ImpactSummary {
  direct_count: number;
  transitive_count: number;
  total_affected: number;
  suggested_tests_count: number;
  max_depth_reached: number;
}

export interface UnresolvedDependency {
  source_file: string;
  specifier: string;
  line: number;
  reason: string;
}

export interface ImpactAnalysisResult {
  target: ImpactTarget;
  summary: ImpactSummary;
  direct_dependents: DirectDependent[];
  transitive_dependents: TransitiveDependent[];
  suggested_tests: string[];
  unresolved_dependencies: UnresolvedDependency[];
  ai_explanation?: {
    overall_impact: string;
    affected_components: Array<{
      name: string;
      impact_type: string;
      details: string;
    }>;
    potential_breaking_changes: string[];
    recommended_verification: string[];
  } | null;
  limitations: string[];
}

export interface ImpactAnalysisRequest {
  file_path: string;
  symbol_name?: string | null;
  max_depth?: number;
  include_ai_explanation?: boolean;
}

export async function analyzeChangeImpact(
  repositoryId: string,
  request: ImpactAnalysisRequest
): Promise<ImpactAnalysisResult> {
  return await fetchApi(`/repositories/${repositoryId}/impact-analysis`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export interface ChangeSetSummary {
  changed_files_count: number;
  direct_dependents_count: number;
  transitive_dependents_count: number;
  total_blast_radius: number;
  suggested_tests_count: number;
  max_depth_reached: number;
}

export interface ChangedFileDetail {
  path: string;
  change_type: "modified" | "added" | "deleted" | "renamed";
  changed_symbols: string[];
  modified_lines_count: number;
  is_public_api_modified: boolean;
  diff_snippet?: string | null;
  imports_from_changed_files?: string[];
  category?: string;
  category_label?: string;
  classification_reason?: string;
  evidence_details?: string[];
  operational_risks?: string[];
  recommended_validations?: string[];
}

export interface RiskFactor {
  factor: string;
  points: number;
  reason: string;
  dimension?: "code" | "operational" | "boundary";
}

export interface RiskPrioritization {
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  score: number;
  raw_score?: number;
  code_impact_score?: number;
  code_impact_level?: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  operational_risk_score?: number;
  operational_risk_level?: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  factors: RiskFactor[];
  summary_headline?: string;
  explanation?: string;
  dimensions?: Record<string, any>;
}

export interface MergedCausalLink {
  changed_file: string;
  changed_symbols: string[];
  relationship: "direct" | "transitive";
  depth: number;
  import_line: number;
}

export interface MergedDependentFile {
  path: string;
  file_id?: string;
  relationship: "direct" | "transitive";
  min_depth: number;
  caused_by: MergedCausalLink[];
  imported_symbols: string[];
  import_lines: number[];
  dependency_path: string[];
}

export interface SuggestedTest {
  path: string;
  reason: string;
  status: string;
}

export interface AiChangeSetExplanation {
  change_set_id?: string;
  summary: string;
  breaking_risks: string[];
  component_impacts: Array<{
    component: string;
    risk: string;
  }>;
  verification_checklist: string[];
  is_fallback?: boolean;
  validation_status?:
    | "validated"
    | "fallback_validation_failed"
    | "fallback_gemini_unavailable"
    | "fallback_kill_switch_active";
  validation_notes?: string | null;
}

export interface PullRequestAuthor {
  login: string;
  avatar_url?: string | null;
  html_url?: string | null;
}

export interface PullRequestCommitRef {
  ref: string;
  sha: string;
  label?: string | null;
}

export interface SnapshotConsistency {
  status: "verified_match" | "partial_baseline" | "commit_mismatch" | "unknown_baseline" | "content_mismatch";
  is_consistent: boolean;
  snapshot_sha?: string | null;
  pr_base_sha: string;
  warning?: string | null;
  analysis_classification: "complete" | "partial";
  explanation: string;
}

export interface PullRequestItem {
  number: number;
  title: string;
  state: "open" | "closed";
  html_url: string;
  created_at: string;
  updated_at: string;
  draft: boolean;
  author?: PullRequestAuthor | null;
  base: PullRequestCommitRef;
  head: PullRequestCommitRef;
  snapshot_consistency: SnapshotConsistency;
}

export interface PullRequestListResponse {
  repository_id: string;
  github_repo: string;
  total_count: number;
  page: number;
  per_page: number;
  rate_limit_remaining?: number | null;
  rate_limit_reset?: number | null;
  pull_requests: PullRequestItem[];
}

export interface PullRequestAnalysisMetadata {
  pr_number: number;
  title: string;
  html_url: string;
  author?: string | null;
  base_ref: string;
  base_sha: string;
  head_ref: string;
  head_sha: string;
  snapshot_sha?: string | null;
  snapshot_consistency_status:
    | "verified_match"
    | "partial_baseline"
    | "commit_mismatch"
    | "unknown_baseline"
    | "content_mismatch";
  is_consistent: boolean;
  consistency_warning?: string | null;
  analysis_completeness: "complete" | "partial";
}

export interface VerificationCheck {
  category: string;
  title: string;
  description: string;
  target_files: string[];
  status: string;
  execution_notes?: string;
}

export interface ChangeSetAnalysisResponse {
  change_set_id: string;
  repository_id: string;
  summary: ChangeSetSummary;
  risk_prioritization: RiskPrioritization;
  changed_files: ChangedFileDetail[];
  merged_dependents: MergedDependentFile[];
  suggested_tests: SuggestedTest[];
  unresolved_dependencies: UnresolvedDependency[];
  ai_explanation?: AiChangeSetExplanation | null;
  limitations: string[];
  pr_metadata?: PullRequestAnalysisMetadata | null;
  analysis_completeness?: "complete" | "partial";
  verification_recommendations?: VerificationCheck[];
  executed_checks?: any[];
  checks_execution_policy?: string;
  policy_evaluation?: PolicyEvaluationResponse | null;
}

export interface ChangeSetAnalysisRequest {
  diff_text?: string;
  changed_files?: Array<{
    path: string;
    change_type?: string;
    symbols?: string[];
  }>;
  max_depth?: number;
  include_ai_explanation?: boolean;
}

export async function analyzeChangeSetImpact(
  repositoryId: string,
  request: ChangeSetAnalysisRequest
): Promise<ChangeSetAnalysisResponse> {
  return await fetchApi(`/repositories/${repositoryId}/change-set-impact`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export async function linkRepositoryGithub(
  id: string,
  githubUrl: string,
  commitSha?: string
): Promise<Repository> {
  return await fetchApi(`/repositories/${id}/github-link`, {
    method: "PATCH",
    body: JSON.stringify({ github_url: githubUrl, commit_sha: commitSha }),
  });
}

export async function listRepositoryPullRequests(
  id: string,
  state: "open" | "closed" | "all" = "open",
  page: number = 1,
  perPage: number = 20,
  githubToken?: string
): Promise<PullRequestListResponse> {
  const headers: Record<string, string> = {};
  if (githubToken) {
    headers["X-GitHub-Token"] = githubToken;
  }
  return await fetchApi(
    `/repositories/${id}/github/pulls?state=${state}&page=${page}&per_page=${perPage}`,
    {
      method: "GET",
      headers,
    }
  );
}

export async function analyzePullRequestImpact(
  repositoryId: string,
  prNumber: number,
  options?: {
    maxDepth?: number;
    includeAiExplanation?: boolean;
    githubToken?: string;
  }
): Promise<ChangeSetAnalysisResponse> {
  const headers: Record<string, string> = {};
  if (options?.githubToken) {
    headers["X-GitHub-Token"] = options.githubToken;
  }
  return await fetchApi(`/repositories/${repositoryId}/github/pulls/${prNumber}/analyze`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      max_depth: options?.maxDepth ?? 3,
      include_ai_explanation: options?.includeAiExplanation ?? true,
    }),
  });
}

export interface ProvenanceReport {
  repository_id: string;
  repository_name: string;
  github_url: string;
  commit_sha: string;
  provenance_status: string;
  is_fully_verified: boolean;
  pr_analysis_classification: string;
  summary: string;
  total_stored_files: number;
  total_git_blobs: number;
  verified_files_count: number;
  mismatched_files_count: number;
  missing_in_git_count: number;
  unstored_blobs_count: number;
  unindexed_changed_files: string[];
  verified_files: string[];
  mismatched_files: Array<{ path: string; raw_path: string; stored_sha: string; git_sha: string }>;
  missing_in_git: string[];
  unstored_blobs: string[];
}

export async function getRepositoryProvenance(
  repositoryId: string,
  githubToken?: string
): Promise<ProvenanceReport> {
  const headers: Record<string, string> = {};
  if (githubToken) {
    headers["X-GitHub-Token"] = githubToken;
  }
  return await fetchApi(`/repositories/${repositoryId}/provenance`, {
    method: "GET",
    headers,
  });
}

// -------------------------------------------------------------
// Phase 9: Configurable Review Policies & Review Gates
// -------------------------------------------------------------

export type PolicyRuleType =
  | "operational_risk_threshold"
  | "code_impact_threshold"
  | "overall_priority_threshold"
  | "infrastructure_file_changed"
  | "exported_contract_modified"
  | "source_baseline_incomplete"
  | "unresolved_dependencies_present"
  | "verification_gap_present";

export type PolicySeverity = "low" | "medium" | "high" | "critical";

export type PolicyOutcome = "passed" | "triggered" | "unevaluable" | "disabled";

export interface RepositoryPolicy {
  id: string;
  repository_id: string;
  name: string;
  description?: string | null;
  rule_type: PolicyRuleType;
  severity: PolicySeverity;
  is_enabled: boolean;
  parameters: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface PolicyCreateRequest {
  name: string;
  description?: string;
  rule_type: PolicyRuleType;
  severity?: PolicySeverity;
  is_enabled?: boolean;
  parameters?: Record<string, any>;
}

export interface PolicyUpdateRequest {
  name?: string;
  description?: string;
  rule_type?: PolicyRuleType;
  severity?: PolicySeverity;
  is_enabled?: boolean;
  parameters?: Record<string, any>;
}

export interface PolicyEvaluationRuleResult {
  policy_id: string;
  name: string;
  rule_type: PolicyRuleType;
  severity: PolicySeverity;
  is_enabled: boolean;
  outcome: PolicyOutcome;
  configured_condition: string;
  observed_value?: any;
  explanation: string;
  actual_evidence: string[];
  recommended_action?: string | null;
}

export interface PolicyEvaluationSummary {
  total_policies_count?: number;
  total_policies: number;
  enabled_policies_count?: number;
  disabled_policies_count?: number;
  evaluated_count: number;
  passed_count: number;
  triggered_count: number;
  unevaluable_count: number;
  disabled_count: number;
  highest_triggered_severity?: string | null;
  has_blocking_violations: boolean;
}

export interface PolicyEvaluationResponse {
  summary: PolicyEvaluationSummary;
  results: PolicyEvaluationRuleResult[];
  evaluated_at?: string;
  is_authoritative?: boolean;
  evaluation_mode?: "authoritative" | "simulation" | "change_set_preview";
  target_pr_number?: number | null;
  target_commit_sha?: string | null;
  disclaimer: string;
}

export interface PolicyTemplate {
  rule_type: PolicyRuleType;
  name: string;
  description: string;
  severity: PolicySeverity;
  is_enabled: boolean;
  parameters: Record<string, any>;
  category: string;
}

export async function getRepositoryPolicies(
  repositoryId: string
): Promise<RepositoryPolicy[]> {
  return await fetchApi(`/repositories/${repositoryId}/policies`, {
    method: "GET",
  });
}

export async function createRepositoryPolicy(
  repositoryId: string,
  payload: PolicyCreateRequest
): Promise<RepositoryPolicy> {
  return await fetchApi(`/repositories/${repositoryId}/policies`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateRepositoryPolicy(
  repositoryId: string,
  policyId: string,
  payload: PolicyUpdateRequest
): Promise<RepositoryPolicy> {
  return await fetchApi(`/repositories/${repositoryId}/policies/${policyId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function deleteRepositoryPolicy(
  repositoryId: string,
  policyId: string
): Promise<{ detail: string }> {
  return await fetchApi(`/repositories/${repositoryId}/policies/${policyId}`, {
    method: "DELETE",
  });
}

export async function seedStarterPolicies(
  repositoryId: string
): Promise<RepositoryPolicy[]> {
  return await fetchApi(`/repositories/${repositoryId}/policies/seed-starter`, {
    method: "POST",
  });
}

export async function getPolicyTemplates(
  repositoryId: string
): Promise<PolicyTemplate[]> {
  return await fetchApi(`/repositories/${repositoryId}/policies/templates`, {
    method: "GET",
  });
}

export async function evaluateRepositoryPolicies(
  repositoryId: string,
  options: {
    prNumber?: number;
    analysis?: any;
    requireAuthoritative?: boolean;
    githubToken?: string;
  }
): Promise<PolicyEvaluationResponse> {
  const headers: Record<string, string> = {};
  if (options?.githubToken) {
    headers["X-GitHub-Token"] = options.githubToken;
  }
  const payload: Record<string, any> = {};
  if (options.prNumber) payload.pr_number = options.prNumber;
  if (options.analysis) payload.analysis = options.analysis;
  if (options.requireAuthoritative !== undefined) payload.require_authoritative = options.requireAuthoritative;

  return await fetchApi(`/repositories/${repositoryId}/policies/evaluate`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------
// Phase 10: Architecture Comparison & Drift Analysis Types
// ---------------------------------------------------------

export type ComparisonMode = "snapshot_drift" | "cross_repository";
export type ChangeType = "added" | "removed" | "modified" | "coverage_only" | "unchanged";
export type IndicatorSeverity = "info" | "low" | "medium" | "high";

export interface FileChangeItem {
  path: string;
  change_type: ChangeType;
  language: string;
  category: string;
  category_label: string;
  baseline_size?: number | null;
  candidate_size?: number | null;
  is_coverage_difference: boolean;
  details?: string | null;
}

export interface SymbolChangeItem {
  file_path: string;
  symbol_name: string;
  symbol_kind: string;
  change_type: ChangeType;
  is_exported: boolean;
  details: string;
}

export interface DependencyEdgeChangeItem {
  importer_path: string;
  target_path: string;
  change_type: ChangeType;
  imported_symbols: string[];
  is_type_only: boolean;
}

export interface ArchitectureDriftIndicator {
  id: string;
  indicator_type: string;
  severity: IndicatorSeverity;
  title: string;
  description: string;
  evidence: string[];
  affected_components: string[];
  baseline_metric?: any;
  candidate_metric?: any;
}

export interface CoverageAndProvenanceSummary {
  baseline_provenance_status: string;
  candidate_provenance_status: string;
  is_same_canonical_repo: boolean;
  is_same_commit_sha: boolean;
  coverage_verdict: "genuine_drift" | "coverage_difference" | "cross_repository" | "identical_snapshots";
  verdict_explanation: string;
  baseline_total_files: number;
  candidate_total_files: number;
  baseline_code_files: number;
  candidate_code_files: number;
  baseline_unindexed_files_count: number;
  candidate_unindexed_files_count: number;
}

export interface ComparisonMetrics {
  baseline_file_count: number;
  candidate_file_count: number;
  added_files_count: number;
  removed_files_count: number;
  modified_files_count: number;
  unchanged_files_count: number;
  added_exports_count: number;
  removed_exports_count: number;
  modified_exports_count: number;
  added_dependency_edges_count: number;
  removed_dependency_edges_count: number;
  baseline_api_routes_count: number;
  candidate_api_routes_count: number;
  baseline_unresolved_imports_count: number;
  candidate_unresolved_imports_count: number;
  cycles_detected_in_candidate: number;
}

export interface ArchitectureComparisonAiExplanation {
  overall_summary: string;
  structural_changes: string[];
  affected_components: Array<{ component: string; impact: string }>;
  architectural_implications: string[];
  engineering_review_recommendations: string[];
}

export interface ArchitectureComparisonResponse {
  baseline_repository_id: string;
  baseline_repository_name: string;
  baseline_commit_sha?: string | null;
  baseline_github_url?: string | null;
  candidate_repository_id: string;
  candidate_repository_name: string;
  candidate_commit_sha?: string | null;
  candidate_github_url?: string | null;

  comparison_mode: ComparisonMode;
  comparison_mode_label: string;
  is_same_canonical_repo: boolean;
  is_same_commit: boolean;

  coverage_summary: CoverageAndProvenanceSummary;
  metrics: ComparisonMetrics;
  drift_indicators: ArchitectureDriftIndicator[];

  file_changes: FileChangeItem[];
  symbol_changes: SymbolChangeItem[];
  dependency_edge_changes: DependencyEdgeChangeItem[];

  api_route_changes: {
    added: string[];
    removed: string[];
    modified: string[];
  };
  infrastructure_changes: Array<{
    path: string;
    category: string;
    category_label: string;
    change_type: string;
    is_coverage_difference: boolean;
    operational_risks: string[];
    recommended_validations: string[];
    evidence: string[];
  }>;
  unresolved_import_changes: {
    newly_unresolved: Array<{ source: string; specifier: string; line?: number }>;
    resolved: Array<{ source: string; specifier: string; line?: number }>;
    baseline_count: number;
    candidate_count: number;
  };
  dependency_cycles: string[][];
  ai_explanation?: ArchitectureComparisonAiExplanation | null;
  limitations: string[];
}

export async function compareRepositoryArchitectures(
  baselineRepositoryId: string,
  candidateRepositoryId: string,
  includeAiExplanation: boolean = false
): Promise<ArchitectureComparisonResponse> {
  return await fetchApi(`/repositories/${baselineRepositoryId}/compare-architecture`, {
    method: "POST",
    body: JSON.stringify({
      candidate_repository_id: candidateRepositoryId,
      include_ai_explanation: includeAiExplanation,
    }),
  });
}




