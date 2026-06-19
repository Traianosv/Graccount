import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { tenantContext } from '../middleware/tenantContext.js';
import { createCheckoutSession, stripe } from '../services/stripe.js';

const upgradeSchema = z.object({
  tier: z.enum(['STANDARD', 'ENTERPRISE']),
});

export const subscriptionRoutes: FastifyPluginAsync = async (app) => {
  app.addHook('preHandler', tenantContext);

  // ─── Get Current Subscription ────────────────────────────────
  app.get('/', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;

    const subscription = await prisma.subscription.findFirst({
      where: { tenantId },
      orderBy: { createdAt: 'desc' },
    });

    if (!subscription) {
      return reply.status(404).send({ error: 'No subscription found' });
    }

    return { success: true, data: subscription };
  });

  // ─── Create Checkout Session ──────────────────────────────────
  app.post('/checkout', async (request, reply) => {
    const tenantId = request.tenantId;
    const body = upgradeSchema.parse(request.body);

    const successUrl = `${process.env.FRONTEND_URL || 'http://localhost:3000'}/dashboard?success=true`;
    const cancelUrl = `${process.env.FRONTEND_URL || 'http://localhost:3000'}/dashboard?canceled=true`;

    const url = await createCheckoutSession(tenantId, body.tier, successUrl, cancelUrl);

    return { success: true, data: { url } };
  });

  // ─── Cancel Subscription ─────────────────────────────────────
  app.post('/cancel', async (request, reply) => {
    const prisma = request.scopedPrisma;
    const tenantId = request.tenantId;

    const subscription = await prisma.subscription.findFirst({
      where: { tenantId, status: { in: ['ACTIVE', 'TRIALING'] } },
    });

    if (!subscription?.stripeSubscriptionId) {
      return reply.status(400).send({ error: 'No active subscription' });
    }

    await stripe.subscriptions.update(subscription.stripeSubscriptionId, {
      cancel_at_period_end: true,
    });

    await prisma.subscription.update({
      where: { id: subscription.id },
      data: { cancelAtPeriodEnd: true },
    });

    return { success: true, message: 'Subscription will be canceled at period end' };
  });

  // ─── Stripe Webhook ─────────────────────────────────────────
  app.post('/webhook', {
    config: {
      rawBody: true,
    },
  }, async (request, reply) => {
    const signature = request.headers['stripe-signature'] as string;
    const rawBody = request.body as Buffer;

    try {
      // The webhook handler is in services/stripe.ts
      const { handleStripeWebhook } = await import('../services/stripe.js');
      await handleStripeWebhook(rawBody, signature);
      return { success: true };
    } catch (error) {
      console.error('Stripe webhook error:', error);
      return reply.status(400).send({ error: 'Webhook processing failed' });
    }
  });
};