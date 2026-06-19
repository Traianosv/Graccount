import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { prisma } from '../lib/prisma.js';
import { tenantContext } from '../middleware/tenantContext.js';

const createDeadlineSchema = z.object({
  title: z.string().min(1),
  description: z.string().optional(),
  type: z.enum(['TAX_FILING', 'VAT_RETURN', 'SOCIAL_SECURITY', 'CORPORATE', 'SUBSIDY', 'CUSTOM']),
  priority: z.enum(['LOW', 'MEDIUM', 'HIGH', 'CRITICAL']).default('MEDIUM'),
  dueDate: z.string().datetime(),
  isRecurring: z.boolean().default(false),
  cronExpr: z.string().optional(),
  clientProfileId: z.string().optional(),
});

const updateDeadlineSchema = z.object({
  title: z.string().min(1).optional(),
  description: z.string().optional(),
  priority: z.enum(['LOW', 'MEDIUM', 'HIGH', 'CRITICAL']).optional(),
  dueDate: z.string().datetime().optional(),
  completed: z.boolean().optional(),
  googleEventId: z.string().optional(),
  outlookEventId: z.string().optional(),
});

export const deadlineRoutes: FastifyPluginAsync = async (app) => {
  app.addHook('preHandler', tenantContext);

  // ─── List Deadlines ───────────────────────────────────────────
  app.get('/', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;
    const { status, type, from, to } = request.query as any;

    const where: any = { tenantId };
    if (status === 'upcoming') where.completed = false;
    if (status === 'completed') where.completed = true;
    if (type) where.type = type;
    if (from || to) {
      where.dueDate = {};
      if (from) where.dueDate.gte = new Date(from);
      if (to) where.dueDate.lte = new Date(to);
    }

    const deadlines = await prisma.deadline.findMany({
      where,
      orderBy: [{ priority: 'desc' }, { dueDate: 'asc' }],
      include: {
        clientProfile: true,
        alerts: true,
      },
    });

    return { success: true, data: deadlines };
  });

  // ─── Get Single Deadline ─────────────────────────────────────
  app.get('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    const deadline = await prisma.deadline.findUnique({
      where: { id },
      include: {
        clientProfile: true,
        alerts: { include: { user: true } },
      },
    });

    if (!deadline) {
      return reply.status(404).send({ error: 'Deadline not found' });
    }

    return { success: true, data: deadline };
  });

  // ─── Create Deadline ─────────────────────────────────────────
  app.post('/', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;
    const body = createDeadlineSchema.parse(request.body);

    const deadline = await prisma.deadline.create({
      data: {
        tenantId,
        title: body.title,
        description: body.description,
        type: body.type,
        priority: body.priority,
        dueDate: new Date(body.dueDate),
        isRecurring: body.isRecurring,
        cronExpr: body.cronExpr,
        clientProfileId: body.clientProfileId,
      },
    });

    return { success: true, data: deadline };
  });

  // ─── Update Deadline ─────────────────────────────────────────
  app.patch('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);
    const body = updateDeadlineSchema.parse(request.body);

    const deadline = await prisma.deadline.update({
      where: { id },
      data: {
        ...body,
        dueDate: body.dueDate ? new Date(body.dueDate) : undefined,
        completedAt: body.completed ? new Date() : undefined,
      },
    });

    return { success: true, data: deadline };
  });

  // ─── Delete Deadline ─────────────────────────────────────────
  app.delete('/:id', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    await prisma.deadline.delete({ where: { id } });

    return { success: true };
  });

  // ─── Create Alert ───────────────────────────────────────────
  app.post('/:id/alerts', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);
    const user = request.user as { userId: string };
    const body = z.object({
      alertAt: z.string().datetime(),
      channel: z.enum(['EMAIL', 'PUSH', 'SMS']).default('EMAIL'),
    }).parse(request.body);

    const deadline = await prisma.deadline.findUnique({ where: { id } });
    if (!deadline) {
      return reply.status(404).send({ error: 'Deadline not found' });
    }

    const alert = await prisma.deadlineAlert.create({
      data: {
        deadlineId: id,
        userId: user.userId,
        alertAt: new Date(body.alertAt),
        channel: body.channel,
      },
    });

    return { success: true, data: alert };
  });

  // ─── Sync to Google Calendar ─────────────────────────────────
  app.post('/:id/sync-google', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    // TODO: Implement Google Calendar API integration
    // This would use the Google Calendar API to create/update events
    return reply.status(501).send({ error: 'Google Calendar sync not implemented' });
  });

  // ─── Sync to Outlook Calendar ────────────────────────────────
  app.post('/:id/sync-outlook', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const { id } = z.object({ id: z.string() }).parse(request.params);

    // TODO: Implement Microsoft Graph API integration
    return reply.status(501).send({ error: 'Outlook Calendar sync not implemented' });
  });
};