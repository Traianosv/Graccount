import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { tenantContext } from '../middleware/tenantContext.js';
import { prisma } from '../lib/prisma.js';

const searchSchema = z.object({
  query: z.string().min(1),
  source: z.enum(['TAXHEAVEN', 'DIAVGEIA', 'MITOS']).optional(),
  dateFrom: z.string().datetime().optional(),
  dateTo: z.string().datetime().optional(),
  categories: z.array(z.string()).optional(),
  topK: z.coerce.number().min(1).max(100).default(20),
});

export const searchRoutes: FastifyPluginAsync = async (app) => {
  // ─── Smart Search (Vector-based) ─────────────────────────────
  app.post('/', async (request, reply) => {
    const body = searchSchema.parse(request.body);
    const user = request.user as { userId?: string };

    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';

    try {
      // Proxy to worker for vector search
      const response = await fetch(`${workerUrl}/search`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      if (!response.ok) {
        throw new Error('Search failed');
      }

      const results = await response.json();

      // Log search history for analytics
      if (user?.userId) {
        await prisma.searchHistory.create({
          data: {
            userId: user.userId,
            query: body.query,
            filters: body,
            results: results.total || 0,
          },
        });
      }

      return { success: true, data: results };
    } catch (error) {
      // Fallback: simple text search in PostgreSQL
      const articles = await prisma.article.findMany({
        where: {
          OR: [
            { title: { contains: body.query, mode: 'insensitive' } },
            { summary: { contains: body.query, mode: 'insensitive' } },
            { body: { contains: body.query, mode: 'insensitive' } },
          ],
          ...(body.source ? { source: body.source } : {}),
          ...(body.dateFrom ? { publishedAt: { gte: new Date(body.dateFrom) } } : {}),
          ...(body.dateTo ? { publishedAt: { lte: new Date(body.dateTo) } } : {}),
        },
        orderBy: { publishedAt: 'desc' },
        take: body.topK,
      });

      return {
        success: true,
        data: {
          results: articles.map(a => ({
            article_id: a.id,
            title: a.title,
            summary: a.summary,
            source: a.source,
            published_at: a.publishedAt,
            score: 1,
            source_url: a.sourceUrl,
          })),
          total: articles.length,
          query: body.query,
        },
      };
    }
  });

  // ─── Get Search History ───────────────────────────────────────
  app.get('/history', async (request, reply) => {
    const user = request.user as { userId: string };

    const history = await prisma.searchHistory.findMany({
      where: { userId: user.userId },
      orderBy: { createdAt: 'desc' },
      take: 50,
    });

    return { success: true, data: history };
  });

  // ─── Get Search Suggestions ──────────────────────────────────
  app.get('/suggestions', async (request, reply) => {
    const { q } = request.query as { q?: string };
    
    if (!q || q.length < 2) {
      return { success: true, data: [] };
    }

    // Get popular searches for autocomplete
    const suggestions = await prisma.searchHistory.findMany({
      where: { query: { contains: q, mode: 'insensitive' } },
      select: { query: true },
      distinct: ['query'],
      take: 10,
    });

    return { success: true, data: suggestions.map(s => s.query) };
  });

  // ─── Ask AI about an article (Q&A) ──────────────────────────
  app.post('/qa', async (request, reply) => {
    const body = request.body as {
      article_id: string;
      question: string;
      article_context?: {
        id?: string;
        title?: string;
        summary?: string | null;
        body?: string | null;
        source?: 'TAXHEAVEN' | 'DIAVGEIA' | 'MITOS';
        publishedAt?: string | null;
        sourceUrl?: string | null;
      };
    };
    
    if (!body.article_id || !body.question) {
      return reply.status(400).send({ success: false, error: 'Missing article_id or question' });
    }

    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';

    try {
      const response = await fetch(`${workerUrl}/qa/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      if (!response.ok) {
        throw new Error('Q&A request failed');
      }

      const result = await response.json();
      return { success: true, data: result };
    } catch (error) {
      return reply.status(502).send({ success: false, error: 'Q&A service unavailable' });
    }
  });

  // ─── General Chat ─────────────────────────────────────────
  app.post('/chat', async (request, reply) => {
    const body = request.body as { messages: { role: string; content: string }[]; query: string };

    if (!body.query) {
      return reply.status(400).send({ success: false, error: 'Missing query' });
    }

    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';

    try {
      const response = await fetch(`${workerUrl}/chat/message`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      if (!response.ok) {
        throw new Error('Chat request failed');
      }

      const result = await response.json();
      return { success: true, data: result };
    } catch (error) {
      return reply.status(502).send({ success: false, error: 'Chat service unavailable' });
    }
  });

  // ─── LightRAG status / ingestion ─────────────────────────
  app.get('/chat/rag/status', async (_request, reply) => {
    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';

    try {
      const response = await fetch(`${workerUrl}/chat/rag/status`);
      if (!response.ok) {
        throw new Error('LightRAG status request failed');
      }

      const result = await response.json();
      return { success: true, data: result };
    } catch (error) {
      return reply.status(502).send({ success: false, error: 'LightRAG service unavailable' });
    }
  });

  app.post('/chat/rag/ingest', async (_request, reply) => {
    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';

    try {
      const response = await fetch(`${workerUrl}/chat/rag/ingest`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });

      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || 'LightRAG ingestion request failed');
      }

      const result = await response.json();
      return { success: true, data: result };
    } catch (error) {
      return reply.status(502).send({
        success: false,
        error: error instanceof Error ? error.message : 'LightRAG ingestion unavailable',
      });
    }
  });
};
