import type { FastifyRequest, FastifyReply } from 'fastify';
import { prisma } from '../lib/prisma.js';
import type { SubscriptionTier } from '@prisma/client';

/** Feature flags per subscription tier — aligned with PRD §10 pricing */
const TIER_LIMITS: Record<SubscriptionTier, TierConfig> = {
  FREE: {
    historyDays: 3,
    aiSummaries: false,
    sources: ['TAXHEAVEN'],
    maxSeats: 1,
    clientFiltering: false,
    calendarSync: false,
  },
  STANDARD: {
    historyDays: -1, // unlimited
    aiSummaries: true,
    sources: ['TAXHEAVEN', 'DIAVGEIA', 'MITOS'],
    maxSeats: 1,
    clientFiltering: false,
    calendarSync: true,
  },
  ENTERPRISE: {
    historyDays: -1,
    aiSummaries: true,
    sources: ['TAXHEAVEN', 'DIAVGEIA', 'MITOS'],
    maxSeats: 5,
    clientFiltering: true,
    calendarSync: true,
  },
};

interface TierConfig {
  historyDays: number;
  aiSummaries: boolean;
  sources: string[];
  maxSeats: number;
  clientFiltering: boolean;
  calendarSync: boolean;
}

/**
 * Factory: creates a preHandler that checks if the tenant's subscription
 * tier allows the requested feature.
 */
export function requireFeature(feature: keyof TierConfig) {
  return async (request: FastifyRequest, reply: FastifyReply) => {
    const tenantId = request.tenantId;
    if (!tenantId) return reply.code(401).send({ error: 'Unauthenticated' });

    const subscription = await prisma.subscription.findFirst({
      where: { tenantId, status: { in: ['ACTIVE', 'TRIALING'] } },
      orderBy: { createdAt: 'desc' },
    });

    const tier: SubscriptionTier = subscription?.tier ?? 'FREE';
    const config = TIER_LIMITS[tier];

    if (!config[feature]) {
      return reply.code(403).send({
        error: 'Feature not available on your plan',
        feature,
        currentTier: tier,
        requiredTier: feature === 'clientFiltering' ? 'ENTERPRISE' : 'STANDARD',
      });
    }
  };
}

export { TIER_LIMITS, type TierConfig };
