const API_URL = process.env.NEXT_PUBLIC_API_URL || '';

interface ApiResponse<T> {
  success: boolean;
  data?: T;
  error?: string;
}

async function fetchApi<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<ApiResponse<T>> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
  
  try {
    const response = await fetch(`${API_URL}${endpoint}`, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
      },
    });

    const responseJson = await response.json();

    if (!responseJson.success) {
      return { success: false, error: responseJson.error || 'Request failed' };
    }

    return { success: true, data: responseJson.data as T };
  } catch (error) {
    return { success: false, error: 'Network error' };
  }
}

// Auth API
export const authApi = {
  login: (email: string, password: string) =>
    fetchApi<{ token: string; user: any; tenant: any; subscription: any }>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) }
    ),

  register: (email: string, password: string, firstName?: string, lastName?: string, tenantName?: string) =>
    fetchApi<{ token: string; user: any; tenant: any; subscription: any }>(
      '/api/auth/register',
      { method: 'POST', body: JSON.stringify({ email, password, firstName, lastName, tenantName }) }
    ),

  me: () => fetchApi<any>('/api/auth/me'),
};

// Dashboard API
export const dashboardApi = {
  getPulse: () => fetchApi<{ articles: any[]; deadlines: any[] }>('/api/dashboard/pulse'),
};

// Articles API
export const articlesApi = {
  list: (page = 1, limit = 20) =>
    fetchApi<{ data: any[]; pagination: any }>(
      `/api/articles?page=${page}&limit=${limit}`
    ),
  get: (id: string) => fetchApi<any>(`/api/articles/${id}`),
  process: (id: string) =>
    fetchApi<any>(`/api/articles/${id}/process`, { method: 'POST', body: '{}' }),
};

// Deadlines API
export const deadlinesApi = {
  list: () => fetchApi<any[]>('/api/deadlines'),
  create: (data: any) => 
    fetchApi<any>('/api/deadlines', { method: 'POST', body: JSON.stringify(data) }),
};

// Client profiles API
export const clientsApi = {
  list: () => fetchApi<any[]>('/api/clients'),
  create: (data: any) => 
    fetchApi<any>('/api/clients', { method: 'POST', body: JSON.stringify(data) }),
};

// Search API
export const searchApi = {
  search: (query: string, filters?: any) =>
    fetchApi<{ results: any[]; total: number }>(
      '/api/search',
      { method: 'POST', body: JSON.stringify({ query, ...filters }) }
    ),
};

// Q&A API
export const qaApi = {
  ask: (
    article: {
      id: string;
      title?: string;
      summary?: string | null;
      body?: string | null;
      source?: string;
      publishedAt?: string | null;
      sourceUrl?: string | null;
    },
    question: string
  ) =>
    fetchApi<{ article_id: string; question: string; answer: string; disclaimer: string }>(
      '/api/search/qa',
      {
        method: 'POST',
        body: JSON.stringify({
          article_id: article.id,
          question,
          article_context: {
            id: article.id,
            title: article.title,
            summary: article.summary,
            body: article.body,
            source: article.source,
            publishedAt: article.publishedAt,
            sourceUrl: article.sourceUrl,
          },
        }),
      }
    ),
};

// Chat API
export const chatApi = {
  send: (messages: { role: string; content: string }[], query: string) =>
    fetchApi<{ reply: string; disclaimer: string }>(
      '/api/search/chat',
      { method: 'POST', body: JSON.stringify({ messages, query }) }
    ),
};

// Subscription API
export const subscriptionApi = {
  get: () => fetchApi<any>('/api/subscriptions'),
  checkout: (tier: 'STANDARD' | 'ENTERPRISE') =>
    fetchApi<{ url: string }>('/api/subscriptions/checkout', {
      method: 'POST',
      body: JSON.stringify({ tier }),
    }),
};

export { API_URL };
