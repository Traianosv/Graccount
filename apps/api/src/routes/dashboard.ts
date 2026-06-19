import type { FastifyPluginAsync } from 'fastify';
import { prisma } from '../lib/prisma.js';
import { isDatabaseUnavailableError } from '../lib/prismaErrors.js';

export const dashboardRoutes: FastifyPluginAsync = async (app) => {
  app.get('/pulse', async (request, reply) => {
    const user = request.user as { userId: string; tenantId: string } | null;
    
    if (!user) {
      return reply.status(401).send({ error: 'Unauthorized' });
    }

    try {
      // Check subscription tier
      const sub = await prisma.subscription.findFirst({
        where: { tenantId: user.tenantId, status: { in: ['ACTIVE', 'TRIALING'] } },
        orderBy: { createdAt: 'desc' },
      });

      const hasEnterprise = sub?.tier === 'ENTERPRISE';

      // Get client industries for filtering
      let targetIndustries: string[] = [];
      if (hasEnterprise) {
        const clients = await prisma.clientProfile.findMany({
          where: { tenantId: user.tenantId, isActive: true },
          select: { industry: true }
        });
        targetIndustries = clients
          .map(c => c.industry)
          .filter((i): i is string => !!i);
      }

      // Query global articles
      const articles = await prisma.article.findMany({
        where: { status: 'PROCESSED' },
        orderBy: { priority: 'asc' },
        take: 20,
      });

      // Query tenant's deadlines
      const deadlines = await prisma.deadline.findMany({
        where: {
          tenantId: user.tenantId,
          completed: false,
          dueDate: { gte: new Date() },
        },
        orderBy: { dueDate: 'asc' },
        take: 20,
      });

      return {
        success: true,
        data: {
          articles,
          deadlines,
          filteredByIndustries: hasEnterprise ? targetIndustries : null
        }
      };
    } catch (error) {
      if (!isDatabaseUnavailableError(error)) {
        throw error;
      }

      const workerUrl = process.env.WORKER_URL || 'http://localhost:8001';
      let fallbackArticles: Array<{
        id: string;
        title: string;
        summary: string | null;
        priority: 'URGENT' | 'STRUCTURAL' | 'INFORMATIONAL';
        source: 'TAXHEAVEN' | 'DIAVGEIA' | 'MITOS';
        publishedAt: string | null;
        sourceUrl: string | null;
      }> = [];

      try {
        const response = await fetch(`${workerUrl}/radar/latest`);
        if (response.ok) {
          const payload = await response.json() as {
            items?: Array<{
              external_id?: string;
              title?: string;
              summary?: string | null;
              priority?: 'URGENT' | 'STRUCTURAL' | 'INFORMATIONAL';
              source?: 'TAXHEAVEN' | 'DIAVGEIA' | 'MITOS';
              published_at?: string | null;
              source_url?: string | null;
            }>;
          };

          fallbackArticles = (payload.items || []).map((item) => ({
            id: item.external_id || `fallback_${Math.random().toString(36).slice(2, 10)}`,
            title: item.title || 'Untitled',
            summary: item.summary || null,
            priority: item.priority || 'INFORMATIONAL',
            source: item.source || 'TAXHEAVEN',
            publishedAt: item.published_at || null,
            sourceUrl: item.source_url || null,
          }));
        }
      } catch (_workerError) {
        fallbackArticles = [];
      }

      return {
        success: true,
        data: {
          articles: fallbackArticles,
          deadlines: [],
          filteredByIndustries: null,
        },
      };
    }
  });
};
