import type { FastifyRequest, FastifyReply } from 'fastify';
import { prisma, scopedPrisma } from '../lib/prisma.js';

declare module 'fastify' {
  interface FastifyRequest {
    tenantId: string;
    scopedPrisma: ReturnType<typeof scopedPrisma>;
    user?: any;
  }
}

/**
 * Middleware: extracts tenantId from the authenticated JWT,
 * verifies the tenant exists, and attaches a scoped Prisma client
 * that auto-filters all queries by tenant.
 */
export async function tenantContext(request: FastifyRequest, reply: FastifyReply) {
  const tenantId = (request.user as { tenantId?: string })?.tenantId;

  if (!tenantId) {
    return reply.code(401).send({ error: 'No tenant context in token' });
  }

  const tenant = await prisma.tenant.findUnique({ where: { id: tenantId } });
  if (!tenant) {
    return reply.code(403).send({ error: 'Invalid tenant' });
  }

  request.tenantId = tenantId;
  request.scopedPrisma = scopedPrisma(tenantId);
}
