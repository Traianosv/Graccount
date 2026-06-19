'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { 
  LayoutDashboard, 
  Calendar, 
  Search, 
  Bell, 
  Settings, 
  FileText, 
  Clock, 
  ChevronRight,
  ChevronDown,
  AlertCircle,
  TrendingUp,
  Building2,
  LogIn,
  UserPlus,
  MessageSquare,
  Sparkles
} from 'lucide-react';
import { authApi, dashboardApi, qaApi, searchApi, articlesApi, API_URL } from '@/lib/api';

type Priority = 'URGENT' | 'STRUCTURAL' | 'INFORMATIONAL';
type Source = 'TAXHEAVEN' | 'DIAVGEIA' | 'MITOS';

interface Article {
  id: string;
  title: string;
  summary: string | null;
  body?: string | null;
  priority: Priority;
  source: Source;
  publishedAt: string | null;
  sourceUrl: string | null;
}

interface Deadline {
  id: string;
  title: string;
  type: string;
  dueDate: string;
  priority: string;
}

const priorityColors = {
  URGENT: 'bg-red-50 text-red-700 border-red-200',
  STRUCTURAL: 'bg-blue-50 text-blue-700 border-blue-200',
  INFORMATIONAL: 'bg-green-50 text-green-700 border-green-200',
};

const priorityLabels = {
  URGENT: 'Επείγον',
  STRUCTURAL: 'Δομικό',
  INFORMATIONAL: 'Ενημερωτικό',
};

export default function Dashboard() {
  const router = useRouter();
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [qaArticleId, setQaArticleId] = useState<string | null>(null);
  const [qaQuestion, setQaQuestion] = useState('');
  const [qaLoading, setQaLoading] = useState<string | null>(null);
  const [qaAnswers, setQaAnswers] = useState<Record<string, string>>({});
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login');
  const [authForm, setAuthForm] = useState({
    email: '',
    password: '',
    firstName: '',
    lastName: '',
    tenantName: '',
  });
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [articles, setArticles] = useState<Article[]>([]);
  const [deadlines, setDeadlines] = useState<Deadline[]>([]);
  const [activeFilter, setActiveFilter] = useState<'all' | 'tax' | 'labor'>('all');
  const [searchResults, setSearchResults] = useState<any[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [summarizingId, setSummarizingId] = useState<string | null>(null);

  const TAX_KEYWORDS = ['φορο', 'φπα', 'ενφια', 'ε9', 'tax', 'vat', 'δήλωση', 'φόρο', 'εκκαθαριστ', 'εισόδημα', 'τέλο'];
  const LABOR_KEYWORDS = ['εργασί', 'μισθ', 'ασφαλιστ', 'εισφορ', 'απδ', 'εργάνη', 'πρόσληψ', 'απόλυσ', 'συνταξ', 'τεκα'];
  const filteredArticles = activeFilter === 'all' ? articles : articles.filter(a => {
    const text = `${a.title} ${a.summary || ''}`.toLowerCase();
    const keywords = activeFilter === 'tax' ? TAX_KEYWORDS : LABOR_KEYWORDS;
    return keywords.some(kw => text.includes(kw));
  });

  useEffect(() => {
    const token = localStorage.getItem('token');
    if (token) {
      setIsLoggedIn(true);
      fetchDashboard();
    } else {
      setIsLoading(false);
    }
  }, []);

  const fetchDashboard = async () => {
    setIsLoading(true);
    const result = await dashboardApi.getPulse();
    if (result.success && result.data) {
      setArticles(result.data.articles || []);
      setDeadlines(result.data.deadlines || []);
    }
    setIsLoading(false);
  };

  const handleSummarize = async (article: Article) => {
    if (summarizingId === article.id || article.summary) return;
    setSummarizingId(article.id);
    const result = await articlesApi.process(article.id);
    if (result.success && result.data) {
      setArticles(prev => prev.map(a => a.id === article.id ? { ...a, ...result.data } : a));
    }
    setSummarizingId(null);
  };

  const handleToggleExpand = (article: Article) => {
    if (expandedId === article.id) {
      setExpandedId(null);
    } else {
      setExpandedId(article.id);
      handleSummarize(article);
    }
  };

  const handleSearch = async () => {
    const q = searchQuery.trim();
    if (!q) return;
    setSearching(true);
    setSearchResults(null);
    const result = await searchApi.search(q);
    if (result.success && result.data) {
      setSearchResults(result.data.results || []);
    } else {
      setSearchResults([]);
    }
    setSearching(false);
  };

  const handleClearSearch = () => {
    setSearchQuery('');
    setSearchResults(null);
  };

  const handleAskAi = async (article: Article) => {
    if (!qaQuestion.trim()) return;
    setQaLoading(article.id);
    setQaAnswers(prev => ({ ...prev, [article.id]: '' }));
    const result = await qaApi.ask(article, qaQuestion);
    if (result.success && result.data) {
      setQaAnswers(prev => ({ ...prev, [article.id]: result.data!.answer }));
    } else {
      setQaAnswers(prev => ({ ...prev, [article.id]: 'Σφάλμα: Δεν ήταν δυνατή η λήψη απάντησης.' }));
    }
    setQaLoading(null);
  };

  const handleAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    let result;
    if (authMode === 'login') {
      result = await authApi.login(authForm.email, authForm.password);
    } else {
      result = await authApi.register(authForm.email, authForm.password, authForm.firstName, authForm.lastName, authForm.tenantName);
    }
    if (result.success && result.data?.token) {
      localStorage.setItem('token', result.data.token);
      setIsLoggedIn(true);
      setShowAuthModal(false);
      fetchDashboard();
    } else {
      alert(result.error || 'Authentication failed');
    }
    setIsLoading(false);
  };

  const handleLogout = () => {
    localStorage.removeItem('token');
    setIsLoggedIn(false);
    setArticles([]);
    setDeadlines([]);
  };

  const urgentCount = articles.filter(a => a.priority === 'URGENT').length;
  const newArticlesCount = articles.length;
  const deadlinesCount = deadlines.length;

  if (isLoading) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600 mx-auto mb-4"></div>
          <p className="text-gray-500">Φόρτωση...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white border-b border-gray-200 sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 bg-blue-600 rounded-lg flex items-center justify-center">
                <TrendingUp className="w-6 h-6 text-white" />
              </div>
              <span className="text-xl font-bold text-gray-900">Graccount</span>
            </div>
            <div className="flex-1 max-w-xl mx-8">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-400" />
                <input type="text" placeholder="Αναζήτηση..." value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleSearch(); }}
                  className="w-full pl-10 pr-12 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
                />
                {searchQuery && (
                  <button onClick={searchResults !== null ? handleClearSearch : handleSearch}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                  >
                    {searchResults !== null ? <span className="text-xs">×</span> : <Search className="w-4 h-4" />}
                  </button>
                )}
              </div>
            </div>
            <nav className="flex items-center gap-2">
              {isLoggedIn ? (
                <>
                  <button className="p-2 text-gray-500 hover:text-gray-700 hover:bg-gray-100 rounded-lg"><Bell className="w-5 h-5" /></button>
                  <button className="p-2 text-gray-500 hover:text-gray-700 hover:bg-gray-100 rounded-lg"><Settings className="w-5 h-5" /></button>
                  <button onClick={handleLogout} className="px-3 py-1.5 text-sm text-gray-600 hover:text-gray-800">Έξοδος</button>
                </>
              ) : (
                <button onClick={() => setShowAuthModal(true)} className="btn-primary flex items-center gap-2">
                  <LogIn className="w-4 h-4" /> Σύνδεση
                </button>
              )}
            </nav>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
        {!isLoggedIn ? (
          <div className="text-center py-20">
            <div className="w-20 h-20 bg-blue-100 rounded-full flex items-center justify-center mx-auto mb-6">
              <TrendingUp className="w-10 h-10 text-blue-600" />
            </div>
            <h1 className="text-3xl font-bold text-gray-900 mb-4">Καλωσήρθατε στο Graccount</h1>
            <p className="text-gray-600 mb-8 max-w-2xl mx-auto">
              Ο ψηφιακός βοηθός συμμόρφωσης για λογιστές.
            </p>
            <div className="flex justify-center gap-4">
              <button onClick={() => { setAuthMode('login'); setShowAuthModal(true); }} className="btn-primary px-6 py-3">Σύνδεση</button>
              <button onClick={() => { setAuthMode('register'); setShowAuthModal(true); }} className="btn-secondary px-6 py-3 flex items-center gap-2">
                <UserPlus className="w-4 h-4" /> Εγγραφή
              </button>
            </div>
          </div>
        ) : (
          <>
            {/* Stats */}
            <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-6">
              <div className="card p-4 cursor-pointer hover:shadow-md transition-shadow" onClick={() => { setSearchResults(null); setActiveFilter('all'); }}>
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-red-100 rounded-lg"><AlertCircle className="w-5 h-5 text-red-600" /></div>
                  <div><p className="text-sm text-gray-500">Επείγοντα</p><p className="text-2xl font-bold">{urgentCount}</p></div>
                </div>
              </div>
              <div className="card p-4 cursor-pointer hover:shadow-md transition-shadow" onClick={() => { setSearchResults(null); setActiveFilter('all'); }}>
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-blue-100 rounded-lg"><FileText className="w-5 h-5 text-blue-600" /></div>
                  <div><p className="text-sm text-gray-500">Νέα Άρθρα</p><p className="text-2xl font-bold">{newArticlesCount}</p></div>
                </div>
              </div>
              <div className="card p-4 cursor-pointer hover:shadow-md transition-shadow" onClick={() => document.getElementById('deadlines-section')?.scrollIntoView({ behavior: 'smooth' })}>
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-orange-100 rounded-lg"><Clock className="w-5 h-5 text-orange-600" /></div>
                  <div><p className="text-sm text-gray-500">Προθεσμίες</p><p className="text-2xl font-bold">{deadlinesCount}</p></div>
                </div>
              </div>
              <div className="card p-4 cursor-pointer hover:shadow-md transition-shadow" onClick={() => { setSearchResults(null); setActiveFilter('all'); }}>
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-green-100 rounded-lg"><Building2 className="w-5 h-5 text-green-600" /></div>
                  <div><p className="text-sm text-gray-500">Πελάτες</p><p className="text-2xl font-bold">-</p></div>
                </div>
              </div>
              <div className="card p-4 cursor-pointer hover:shadow-md transition-shadow bg-purple-50 border border-purple-200" onClick={() => router.push('/chat')}>
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-purple-100 rounded-lg"><Sparkles className="w-5 h-5 text-purple-600" /></div>
                  <div><p className="text-sm font-medium text-purple-700">Ask AI</p><p className="text-xs text-purple-500">Ρωτήστε για νόμους</p></div>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              {searchResults !== null ? (
                <div className="lg:col-span-2 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-lg font-semibold flex items-center gap-2"><Search className="w-5 h-5" /> Αποτελέσματα αναζήτησης</h2>
                    <button onClick={handleClearSearch} className="text-sm text-blue-600 hover:underline">Επιστροφή στο Pulse</button>
                  </div>
                  {searching ? (
                    <div className="card p-8 text-center text-gray-500">
                      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600 mx-auto mb-4" /> Αναζήτηση...
                    </div>
                  ) : searchResults.length === 0 ? (
                    <div className="card p-8 text-center text-gray-500">Δεν βρέθηκαν αποτελέσματα για "{searchQuery}"</div>
                  ) : (
                    searchResults.map((r: any) => (
                      <article key={r.article_id} className="card p-4 overflow-hidden border-l-4 border-l-blue-500">
                        <div className="flex items-start gap-4">
                          <div className="flex-1">
                            <div className="flex items-center gap-2 mb-2">
                              <span className="text-xs text-gray-500">{r.source}</span>
                              {r.published_at && <span className="text-xs text-gray-400">{new Date(r.published_at).toLocaleDateString('el-GR')}</span>}
                              <span className="text-xs text-gray-400">Βαθμός: {(r.score * 100).toFixed(0)}%</span>
                            </div>
                            <h3 className="font-semibold text-gray-900 mb-1">{r.title}</h3>
                            {r.summary && <p className="text-sm text-gray-600 line-clamp-2">{r.summary}</p>}
                          </div>
                        </div>
                      </article>
                    ))
                  )}
                </div>
              ) : (
                <div className="lg:col-span-2 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-lg font-semibold flex items-center gap-2"><LayoutDashboard className="w-5 h-5" /> The Pulse</h2>
                    <div className="flex gap-2">
                      {(['all', 'tax', 'labor'] as const).map(f => (
                        <button key={f} onClick={() => setActiveFilter(f)}
                          className={`text-sm px-3 py-1 rounded-full transition-colors ${activeFilter === f ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200 text-gray-700'}`}
                        >{f === 'all' ? 'Όλα' : f === 'tax' ? 'Φορολογικά' : 'Εργασιακά'}</button>
                      ))}
                    </div>
                  </div>
                  {filteredArticles.length === 0 ? (
                    <div className="card p-8 text-center text-gray-500">
                      {articles.length === 0 ? 'Δεν υπάρχουν άρθρα.' : 'Δεν βρέθηκαν άρθρα για αυτή την κατηγορία.'}
                    </div>
                  ) : (
                    filteredArticles.map((article) => (
                      <article key={article.id} className={`card overflow-hidden transition-shadow border-l-4 ${article.priority === 'URGENT' ? 'border-l-red-500' : article.priority === 'STRUCTURAL' ? 'border-l-blue-500' : 'border-l-green-500'}`}>
                        <div className="p-4 cursor-pointer hover:bg-gray-50 transition-colors" onClick={() => handleToggleExpand(article)}>
                          <div className="flex items-start justify-between gap-4">
                            <div className="flex-1">
                              <div className="flex items-center gap-2 mb-2">
                                <span className={`px-2 py-0.5 text-xs font-medium rounded-full ${priorityColors[article.priority]}`}>{priorityLabels[article.priority]}</span>
                                <span className="text-xs text-gray-500">{article.source}</span>
                                {article.publishedAt && <span className="text-xs text-gray-400">{new Date(article.publishedAt).toLocaleDateString('el-GR')}</span>}
                              </div>
                              <h3 className="font-semibold text-gray-900 mb-1">{article.title}</h3>
                              <p className="text-sm text-gray-600 line-clamp-2">{article.summary || ''}</p>
                            </div>
                            <button onClick={(e) => { e.stopPropagation(); handleToggleExpand(article); }}
                              className="p-1 hover:bg-gray-100 rounded-lg transition-colors flex-shrink-0"
                            >{expandedId === article.id ? <ChevronDown className="w-5 h-5 text-gray-400" /> : <ChevronRight className="w-5 h-5 text-gray-400" />}</button>
                          </div>
                        </div>
                        {expandedId === article.id && (
                          <div className="px-4 pb-4 pt-0 border-t border-gray-100">
                            <div className="mt-3 space-y-3">
                              {summarizingId === article.id ? (
                                <div className="flex items-center gap-2 text-sm text-gray-500 py-2">
                                  <span className="animate-spin inline-block w-4 h-4 border-2 border-blue-600 border-t-transparent rounded-full" />
                                  Δημιουργία περίληψης...
                                </div>
                              ) : (
                                <>
                              {article.summary && <div><h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Σύνοψη</h4><p className="text-sm text-gray-700">{article.summary}</p></div>}
                              {(article as any).actionRequired && (
                                <div><h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Απαιτούμενες ενέργειες</h4>
                                  <ul className="list-disc list-inside text-sm text-gray-700 space-y-1">
                                    {((article as any).actionRequired as string || '').split('\n').filter(Boolean).map((step: string, i: number) => <li key={i}>{step}</li>)}
                                  </ul>
                                </div>
                              )}
                              {(article as any).affectedParties && <div><h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Επηρεαζόμενοι</h4><p className="text-sm text-gray-700">{(article as any).affectedParties}</p></div>}
                              <div className="flex items-center gap-3 pt-2">
                                {article.sourceUrl && <a href={article.sourceUrl} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm text-blue-600 hover:underline font-medium"><FileText className="w-4 h-4" /> Προβολή πηγής</a>}
                                <button onClick={() => setQaArticleId(qaArticleId === article.id ? null : article.id)} className="inline-flex items-center gap-1 text-sm text-purple-600 hover:text-purple-700 hover:underline font-medium"><MessageSquare className="w-4 h-4" /> Ask AI</button>
                              </div>
                              {qaArticleId === article.id && (
                                <div className="bg-purple-50 rounded-lg p-3 space-y-2">
                                  <div className="flex gap-2">
                                    <input type="text" placeholder="Κάντε μια ερώτηση..." value={qaQuestion} onChange={(e) => setQaQuestion(e.target.value)}
                                      onKeyDown={(e) => { if (e.key === 'Enter') handleAskAi(article); }}
                                      className="flex-1 px-3 py-2 text-sm border border-purple-200 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-transparent outline-none"
                                    />
                                    <button onClick={() => handleAskAi(article)} disabled={qaLoading === article.id || !qaQuestion.trim()}
                                      className="px-4 py-2 bg-purple-600 text-white text-sm font-medium rounded-lg hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                                    >{qaLoading === article.id ? <span className="flex items-center gap-1"><span className="animate-spin inline-block w-3 h-3 border-2 border-white border-t-transparent rounded-full" /> ...</span> : 'Ρώτησε'}</button>
                                  </div>
                                  {qaAnswers[article.id] && (
                                    <div className="text-sm text-gray-700 bg-white rounded p-2 border border-purple-100">
                                      <p className="whitespace-pre-wrap">{qaAnswers[article.id]}</p>
                                      <p className="text-xs text-gray-400 mt-2">AI-generated answer based on this article. Verify at the original source.</p>
                                    </div>
                                  )}
                                </div>
                              )}
                              </> 
                              )}
                            </div>
                          </div>
                        )}  
                      </article>
                    ))
                  )}
                </div>
              )}

              {/* Calendar / Deadlines */}
              <div id="deadlines-section" className="space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-semibold flex items-center gap-2"><Calendar className="w-5 h-5" /> Προθεσμίες</h2>
                  <button className="text-sm text-blue-600 hover:underline">Προβολή ημερολογίου</button>
                </div>
                {deadlines.length === 0 ? (
                  <div className="card p-4 text-center text-gray-500 text-sm">Δεν υπάρχουν προθεσμίες</div>
                ) : (
                  <div className="card divide-y divide-gray-100">
                    {deadlines.map((deadline) => (
                      <div key={deadline.id} className="p-3 hover:bg-gray-50 cursor-pointer">
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-sm">{deadline.title}</span>
                          <span className={`text-xs px-2 py-0.5 rounded-full ${deadline.priority === 'CRITICAL' ? 'bg-red-100 text-red-700' : deadline.priority === 'HIGH' ? 'bg-orange-100 text-orange-700' : 'bg-gray-100 text-gray-600'}`}>{deadline.priority}</span>
                        </div>
                        <div className="flex items-center gap-1 mt-1 text-sm text-gray-500">
                          <Clock className="w-3 h-3" />
                          {new Date(deadline.dueDate).toLocaleDateString('el-GR', { day: 'numeric', month: 'short' })}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                <div className="card p-4">
                  <h3 className="font-medium text-gray-900 mb-2">Φιλτράρισμα πελατών</h3>
                  <p className="text-sm text-gray-500 mb-3">Enterprise πακέτο</p>
                  <div className="flex flex-wrap gap-2">
                    {['HORECA', 'RETAIL', 'HEALTH', 'TECH'].map(i => <button key={i} className="text-xs px-2 py-1 bg-gray-100 hover:bg-gray-200 rounded">{i}</button>)}
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>

      {/* Auth Modal */}
      {showAuthModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg p-6 w-full max-w-md mx-4">
            <h2 className="text-xl font-bold mb-4">{authMode === 'login' ? 'Σύνδεση' : 'Εγγραφή'}</h2>
            <form onSubmit={handleAuth} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Email</label>
                <input type="email" value={authForm.email} onChange={(e) => setAuthForm({...authForm, email: e.target.value})} className="input" required />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Κωδικός</label>
                <input type="password" value={authForm.password} onChange={(e) => setAuthForm({...authForm, password: e.target.value})} className="input" required minLength={8} />
              </div>
              {authMode === 'register' && (
                <>
                  <div className="grid grid-cols-2 gap-4">
                    <div><label className="block text-sm font-medium text-gray-700 mb-1">Όνομα</label><input type="text" value={authForm.firstName} onChange={(e) => setAuthForm({...authForm, firstName: e.target.value})} className="input" /></div>
                    <div><label className="block text-sm font-medium text-gray-700 mb-1">Επώνυμο</label><input type="text" value={authForm.lastName} onChange={(e) => setAuthForm({...authForm, lastName: e.target.value})} className="input" /></div>
                  </div>
                  <div><label className="block text-sm font-medium text-gray-700 mb-1">Επωνυμία</label><input type="text" value={authForm.tenantName} onChange={(e) => setAuthForm({...authForm, tenantName: e.target.value})} className="input" required /></div>
                </>
              )}
              <button type="submit" className="btn-primary w-full" disabled={isLoading}>{isLoading ? '...' : authMode === 'login' ? 'Σύνδεση' : 'Εγγραφή'}</button>
            </form>
            <div className="mt-4 text-center">
              <button onClick={() => setAuthMode(authMode === 'login' ? 'register' : 'login')} className="text-sm text-blue-600 hover:underline">
                {authMode === 'login' ? 'Εγγραφή' : 'Σύνδεση'}
              </button>
            </div>
            <button onClick={() => setShowAuthModal(false)} className="mt-4 w-full text-center text-gray-500 hover:text-gray-700">Ακύρωση</button>
          </div>
        </div>
      )}
    </div>
  );
}
