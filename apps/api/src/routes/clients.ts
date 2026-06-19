import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { tenantContext } from '../middleware/tenantContext.js';
import { requireFeature } from '../middleware/tierGate.js';

const createClientSchema = z.object({
  companyName: z.string().optional(),
  vatNumber: z.string().optional(),
  taxOffice: z.string().optional(),
  legalForm: z.string().optional(),
  industry: z.string().optional(),
  contactName: z.string().optional(),
  contactEmail: z.string().email().optional().or(z.literal('')),
  contactPhone: z.string().optional(),
  address: z.string().optional(),
  notes: z.string().optional(),
});

const updateClientSchema = createClientSchema.partial().extend({
  isActive: z.boolean().optional(),
});

export const clientRoutes: FastifyPluginAsync = async (app) => {
  app.addHook('preHandler', tenantContext);

  // ─── List Clients (Premium feature) ──────────────────────────
  app.get('/', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;
    const { industry, isActive, search } = request.query as any;

    // Check if user has Premium features
    const subscription = await prisma.subscription.findFirst({
      where: { tenantId, status: { in: ['ACTIVE', 'TRIALING'] } },
    });

    if (!subscription || subscription.tier === 'FREE') {
      return reply.status(403).send({ 
        error: 'Client filtering is a Premium feature. Upgrade to Standard or Enterprise.' 
      });
    }

    const where: any = { tenantId };
    if (industry) where.industry = industry;
    if (isActive !== undefined) where.isActive = isActive === 'true';
    if (search) {
      where.OR = [
        { companyName: { contains: search, mode: 'insensitive' } },
        { vatNumber: { contains: search, mode: 'insensitive' } },
        { contactName: { contains: search, mode: 'insensitive' } },
      ];
    }

    const clients = await prisma.clientProfile.findMany({
      where,
      orderBy: { companyName: 'asc' },
      include: {
        deadlines: {
          where: { completed: false },
          orderBy: { dueDate: 'asc' },
          take: 5,
        },
      },
    });

    return { success: true, data: clients };
  });

  // ─── Get Single Client ───────────────────────────────────────
  app.get('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    const client = await prisma.clientProfile.findUnique({
      where: { id },
      include: {
        deadlines: {
          orderBy: { dueDate: 'asc' },
        },
      },
    });

    if (!client) {
      return reply.status(404).send({ error: 'Client not found' });
    }

    return { success: true, data: client };
  });

  // ─── Create Client ───────────────────────────────────────────
  app.post('/', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;
    const body = createClientSchema.parse(request.body);

    const client = await prisma.clientProfile.create({
      data: {
        tenantId,
        ...body,
      },
    });

    return { success: true, data: client };
  });

  // ─── Update Client ───────────────────────────────────────────
  app.patch('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);
    const body = updateClientSchema.parse(request.body);

    const client = await prisma.clientProfile.update({
      where: { id },
      data: body,
    });

    return { success: true, data: client };
  });

  // ─── Delete Client ───────────────────────────────────────────
  app.delete('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    await prisma.clientProfile.delete({ where: { id } });

    return { success: true };
  });

  // ─── Get Client Industries (for filtering) ──────────────────
  app.get('/industries', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;

    const clients = await prisma.clientProfile.findMany({
      where: { tenantId, isActive: true },
      select: { industry: true },
      distinct: ['industry'],
    });

    const industries = clients
      .map(c => c.industry)
      .filter((i): i is string => !!i);

    return { success: true, data: industries };
  });
};