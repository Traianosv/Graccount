import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { prisma } from '../lib/prisma.js';

const paginationSchema = z.object({
  page: z.coerce.number().min(1).default(1),
  limit: z.coerce.number().min(1).max(100).default(20),
  source: z.enum(['TAXHEAVEN', 'DIAVGEIA', 'MITOS', 'MANUAL']).optional(),
  priority: z.enum(['URGENT', 'STRUCTURAL', 'INFORMATIONAL']).optional(),
  status: z.enum(['PENDING', 'PROCESSED', 'ARCHIVED']).optional(),
  category: z.string().optional(),
});

export const articleRoutes: FastifyPluginAsync = async (app) => {
  // ─── List Articles (The Pulse) ───────────────────────────────
  app.get('/', async (request, reply) => {
    const { page, limit, source, priority, status, category } = paginationSchema.parse(request.query);

    const where: any = {};
    if (source) where.source = source;
    if (priority) where.priority = priority;
    if (status) where.status = status;

    const [articles, total] = await Promise.all([
      prisma.article.findMany({
        where,
        orderBy: [{ priority: 'asc' }, { publishedAt: 'desc' }],
        skip: (page - 1) * limit,
        take: limit,
        include: {
          categories: { include: { category: true } },
          extractedDates: true,
        },
      }),
      prisma.article.count({ where }),
    ]);

    return {
      success: true,
      data: articles,
      pagination: {
        page,
        limit,
        total,
        totalPages: Math.ceil(total / limit),
      },
    };
  });

  // ─── Get Single Article ───────────────────────────────────────
  app.get('/:id', async (request, reply) => {
    const { id } = z.object({ id: z.string() }).parse(request.params);

    const article = await prisma.article.findUnique({
      where: { id },
      include: {
        categories: { include: { category: true } },
        extractedDates: true,
      },
    });

    if (!article) {
      return reply.status(404).send({ error: 'Article not found' });
    }

    // PRD §9: Always include disclaimer and link to original source
    return {
      success: true,
      data: {
        ...article,
        disclaimer: 'AI-generated summary. Verify at the original source.',
      },
    };
  });

  // ─── Save Article (for user) ─────────────────────────────────
  app.post('/:id/save', async (request, reply) => {
    const { id } = z.object({ id: z.string() }).parse(request.params);
    const user = request.user as { userId: string; tenantId: string };
    const body = z.object({ notes: z.string().optional() }).parse(request.body);

    const article = await prisma.article.findUnique({ where: { id } });
    if (!article) {
      return reply.status(404).send({ error: 'Article not found' });
    }

    const saved = await prisma.savedArticle.create({
      data: {
        userId: user.userId,
        articleId: id,
        tenantId: user.tenantId,
        notes: body.notes,
      },
    });

    return { success: true, data: saved };
  });

  // ─── Get User's Saved Articles ────────────────────────────────
  app.get('/saved', async (request, reply) => {
    const user = request.user as { userId: string };

    const saved = await prisma.savedArticle.findMany({
      where: { userId: user.userId },
      include: {
        article: {
          include: {
            categories: { include: { category: true } },
          },
        },
      },
      orderBy: { createdAt: 'desc' },
    });

    return { success: true, data: saved.map(s => s.article) };
  });

  // ─── Process Article (trigger AI) ─────────────────────────────
  app.post('/:id/process', async (request, reply) => {
    const { id } = z.object({ id: z.string() }).parse(request.params);

    const article = await prisma.article.findUnique({ where: { id } });
    if (!article) {
      return reply.status(404).send({ error: 'Article not found' });
    }

    // Call the worker AI pipeline
    const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';
    
    try {
      // Call summarize endpoint
      const summarizeResponse = await fetch(`${workerUrl}/summarize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          article_id: id,
          body: article.body || article.summary || '',
        }),
      });

      if (!summarizeResponse.ok) {
        throw new Error('Summarize failed');
      }

      const summary = await summarizeResponse.json();

      // Call extract dates endpoint
      const datesResponse = await fetch(`${workerUrl}/extract-dates`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          article_id: id,
          body: article.body || article.summary || '',
        }),
      });

      const dates = datesResponse.ok ? (await datesResponse.json()).dates : [];

      // Update article with AI results
      const updated = await prisma.article.update({
        where: { id },
        data: {
          summary: summary.subject,
          actionRequired: summary.action_required?.join('\n') || null,
          affectedParties: summary.affected_parties?.join(', ') || null,
          priority: summary.priority || 'INFORMATIONAL',
          status: 'PROCESSED',
          processedAt: new Date(),
        },
      });

      // Create extracted dates
      if (dates.length > 0) {
        await prisma.extractedDate.createMany({
          data: dates.map((d: any) => ({
            articleId: id,
            date: new Date(d.date),
            kind: d.kind,
            label: d.label,
          })),
        });
      }

      // Create deadline if there are due dates
      const urgentDates = dates.filter((d: any) => d.kind === 'CLOSING');
      if (urgentDates.length > 0) {
        await prisma.deadline.create({
          data: {
            tenantId: article.title, // Would need proper tenant scoping
            title: `Προθεσμία: ${article.title.slice(0, 50)}`,
            type: 'CUSTOM',
            priority: 'HIGH',
            dueDate: new Date(urgentDates[0].date),
          },
        });
      }

      return { success: true, data: updated };
    } catch (error) {
      return reply.status(500).send({ error: 'AI processing failed' });
    }
  });
};