import type { FastifyPluginAsync } from 'fastify';
import { z } from 'zod';
import { prisma } from '../lib/prisma.js';
import { config } from '../config/env.js';
import { hashPassword, isLegacyPasswordHash, verifyPassword } from '../lib/password.js';
import { createDevUser, findDevUserByEmail, findDevUserById, updateDevUser } from '../lib/devAuthStore.js';
import { isDatabaseUnavailableError } from '../lib/prismaErrors.js';

const registerSchema = z.object({
  email: z.string().email(),
  password: z.string().min(8),
  firstName: z.string().optional(),
  lastName: z.string().optional(),
  tenantName: z.string().min(2),
});

const loginSchema = z.object({
  email: z.string().email(),
  password: z.string(),
});

export const authRoutes: FastifyPluginAsync = async (app) => {
  // ─── Register (Tenant + User + Free Subscription) ─────────
  app.post('/register', async (request, reply) => {
    const body = registerSchema.parse(request.body);
    try {
      const existingUser = await prisma.user.findUnique({
        where: { email: body.email },
      });

      if (existingUser) {
        return reply.status(400).send({ success: false, error: 'Email already registered' });
      }

      const tenant = await prisma.tenant.create({
        data: {
          name: body.tenantName,
          slug: body.tenantName.toLowerCase().replace(/\s+/g, '-'),
        },
      });

      const userId = `usr_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const hashedPassword = await hashPassword(body.password);

      const user = await prisma.user.create({
        data: {
          id: userId,
          email: body.email,
          hashedPassword,
          firstName: body.firstName,
          lastName: body.lastName,
          role: 'OWNER',
          tenantId: tenant.id,
          emailVerified: false,
        },
      });

      await prisma.subscription.create({
        data: {
          tenantId: tenant.id,
          stripeCustomerId: `cus_free_${userId}`,
          tier: 'FREE',
          status: 'ACTIVE',
        },
      });

      const token = app.jwt.sign({
        userId: user.id,
        tenantId: tenant.id,
        email: user.email,
      });

      return {
        success: true,
        data: {
          token,
          user: {
            id: user.id,
            email: user.email,
            firstName: user.firstName,
            lastName: user.lastName,
            role: user.role,
          },
          tenant: {
            id: tenant.id,
            name: tenant.name,
            slug: tenant.slug,
          },
          subscription: {
            tier: 'FREE',
          },
        },
      };
    } catch (error) {
      if (!isDatabaseUnavailableError(error)) {
        throw error;
      }

      const existingUser = await findDevUserByEmail(body.email);
      if (existingUser) {
        return reply.status(400).send({ success: false, error: 'Email already registered' });
      }

      const userId = `devusr_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const tenantId = `devtenant_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const tenantSlug = body.tenantName.toLowerCase().replace(/\s+/g, '-');
      const hashedPassword = await hashPassword(body.password);

      const user = await createDevUser({
        id: userId,
        email: body.email,
        hashedPassword,
        firstName: body.firstName,
        lastName: body.lastName,
        role: 'OWNER',
        tenantId,
        tenantName: body.tenantName,
        tenantSlug,
        emailVerified: false,
      });

      const token = app.jwt.sign({
        userId: user.id,
        tenantId: user.tenantId,
        email: user.email,
      });

      return {
        success: true,
        data: {
          token,
          user: {
            id: user.id,
            email: user.email,
            firstName: user.firstName,
            lastName: user.lastName,
            role: user.role,
          },
          tenant: {
            id: user.tenantId,
            name: user.tenantName,
            slug: user.tenantSlug,
          },
          subscription: {
            tier: 'FREE',
          },
        },
      };
    }
  });

  // ─── Login ───────────────────────────────────────────────
  app.post('/login', async (request, reply) => {
    const body = loginSchema.parse(request.body);
    try {
      const user = await prisma.user.findUnique({
        where: { email: body.email },
        include: { tenant: { include: { subscriptions: true } } },
      });

      if (!user) {
        return reply.status(401).send({ success: false, error: 'Invalid credentials' });
      }

      const passwordIsValid = await verifyPassword(body.password, user.hashedPassword);
      if (!passwordIsValid) {
        return reply.status(401).send({ success: false, error: 'Invalid credentials' });
      }

      if (isLegacyPasswordHash(user.hashedPassword)) {
        await prisma.user.update({
          where: { id: user.id },
          data: { hashedPassword: await hashPassword(body.password) },
        });
      }

      await prisma.user.update({
        where: { id: user.id },
        data: { lastLoginAt: new Date() },
      });

      const token = app.jwt.sign({
        userId: user.id,
        tenantId: user.tenantId,
        email: user.email,
      });

      const subscription = user.tenant.subscriptions[0];

      return {
        success: true,
        data: {
          token,
          user: {
            id: user.id,
            email: user.email,
            firstName: user.firstName,
            lastName: user.lastName,
            role: user.role,
          },
          tenant: {
            id: user.tenant.id,
            name: user.tenant.name,
            slug: user.tenant.slug,
          },
          subscription: subscription ? {
            tier: subscription.tier,
            status: subscription.status,
          } : null,
        },
      };
    } catch (error) {
      if (!isDatabaseUnavailableError(error)) {
        throw error;
      }

      const user = await findDevUserByEmail(body.email);
      if (!user) {
        return reply.status(401).send({ success: false, error: 'Invalid credentials' });
      }

      const passwordIsValid = await verifyPassword(body.password, user.hashedPassword);
      if (!passwordIsValid) {
        return reply.status(401).send({ success: false, error: 'Invalid credentials' });
      }

      if (isLegacyPasswordHash(user.hashedPassword)) {
        await updateDevUser(user.id, { hashedPassword: await hashPassword(body.password) });
      }

      const updatedUser = await updateDevUser(user.id, { lastLoginAt: new Date().toISOString() });
      const currentUser = updatedUser || user;

      const token = app.jwt.sign({
        userId: currentUser.id,
        tenantId: currentUser.tenantId,
        email: currentUser.email,
      });

      return {
        success: true,
        data: {
          token,
          user: {
            id: currentUser.id,
            email: currentUser.email,
            firstName: currentUser.firstName,
            lastName: currentUser.lastName,
            role: currentUser.role,
          },
          tenant: {
            id: currentUser.tenantId,
            name: currentUser.tenantName,
            slug: currentUser.tenantSlug,
          },
          subscription: {
            tier: 'FREE',
            status: 'ACTIVE',
          },
        },
      };
    }
  });

  // ─── Me (Get current user) ─────────────────────────────────
  app.get('/me', async (request, reply) => {
    const user = request.user as { userId: string; tenantId: string; email: string };
    if (!user?.userId) {
      return reply.status(401).send({ success: false, error: 'Unauthorized' });
    }

    try {
      const dbUser = await prisma.user.findUnique({
        where: { id: user.userId },
        include: { 
          tenant: { include: { subscriptions: true } },
          briefingPrefs: true,
        },
      });

      if (!dbUser) {
        return reply.status(404).send({ success: false, error: 'User not found' });
      }

      const subscription = dbUser.tenant.subscriptions[0];

      return {
        success: true,
        data: {
          id: dbUser.id,
          email: dbUser.email,
          firstName: dbUser.firstName,
          lastName: dbUser.lastName,
          role: dbUser.role,
          tenant: {
            id: dbUser.tenant.id,
            name: dbUser.tenant.name,
            slug: dbUser.tenant.slug,
          },
          subscription: subscription ? {
            tier: subscription.tier,
            status: subscription.status,
            currentPeriodEnd: subscription.currentPeriodEnd,
          } : null,
          briefingPrefs: dbUser.briefingPrefs,
        },
      };
    } catch (error) {
      if (!isDatabaseUnavailableError(error)) {
        throw error;
      }

      const devUser = await findDevUserById(user.userId);
      if (!devUser) {
        return reply.status(404).send({ success: false, error: 'User not found' });
      }

      return {
        success: true,
        data: {
          id: devUser.id,
          email: devUser.email,
          firstName: devUser.firstName,
          lastName: devUser.lastName,
          role: devUser.role,
          tenant: {
            id: devUser.tenantId,
            name: devUser.tenantName,
            slug: devUser.tenantSlug,
          },
          subscription: {
            tier: 'FREE',
            status: 'ACTIVE',
            currentPeriodEnd: null,
          },
          briefingPrefs: null,
        },
      };
    }
  });
};
