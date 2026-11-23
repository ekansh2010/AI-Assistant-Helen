import { NextResponse } from 'next/server';
import fs from 'fs';
import { AccessToken, type AccessTokenOptions, type VideoGrant } from 'livekit-server-sdk';
import path from 'path';
import { RoomConfiguration } from '@livekit/protocol';
import { rejectCrossOrigin } from '@/lib/same-origin';

// don't cache the results
export const revalidate = 0;

export type ConnectionDetails = {
  serverUrl: string;
  roomName: string;
  participantName: string;
  participantToken: string;
};

function getConfig() {
  const pathsToTry = [
    path.join(process.cwd(), 'user_config.json'), // Project root (correct)
    path.join(process.cwd(), '..', 'user_config.json'), // One level up (fallback)
  ];

  for (const configPath of pathsToTry) {
    try {
      if (fs.existsSync(configPath)) {
        return JSON.parse(fs.readFileSync(configPath, 'utf-8'));
      }
    } catch (e) {
      console.error('Error reading config at', configPath, e);
    }
  }

  console.error('user_config.json not found (looked in project root and its parent).');
  return {};
}

export async function POST(req: Request) {
  const blocked = rejectCrossOrigin(req);
  if (blocked) return blocked;

  try {
    const config = getConfig();

    const API_KEY = config.api_keys?.livekit_key || process.env.LIVEKIT_API_KEY;
    const API_SECRET = config.api_keys?.livekit_secret || process.env.LIVEKIT_API_SECRET;
    const LIVEKIT_URL = config.api_keys?.livekit_url || process.env.LIVEKIT_URL;

    if (!LIVEKIT_URL) {
      throw new Error('LIVEKIT_URL is not defined');
    }
    if (!API_KEY) {
      throw new Error('LIVEKIT_API_KEY is not defined');
    }
    if (!API_SECRET) {
      throw new Error('LIVEKIT_API_SECRET is not defined');
    }

    // Parse agent configuration from request body
    const body = await req.json().catch(() => ({}));
    const agentName: string = body?.room_config?.agents?.[0]?.agent_name;

    // Generate participant token
    const participantName = config.user_name || 'user';
    const participantIdentity = `${participantName}_${Math.floor(Math.random() * 10_000)}`;
    const roomName = `voice_assistant_room_${Math.floor(Math.random() * 10_000)}`;

    const participantToken = await createParticipantToken(
      { identity: participantIdentity, name: participantName },
      roomName,
      API_KEY,
      API_SECRET,
      agentName
    );

    // Return connection details
    const data: ConnectionDetails = {
      serverUrl: LIVEKIT_URL,
      roomName,
      participantToken: participantToken,
      participantName,
    };
    const headers = new Headers({
      'Cache-Control': 'no-store',
    });
    return NextResponse.json(data, { headers });
  } catch (error) {
    if (error instanceof Error) {
      console.error(error);
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
  }
}

function createParticipantToken(
  userInfo: AccessTokenOptions,
  roomName: string,
  apiKey: string,
  apiSecret: string,
  agentName?: string
): Promise<string> {
  const at = new AccessToken(apiKey, apiSecret, {
    ...userInfo,
    ttl: '15m',
  });
  const grant: VideoGrant = {
    room: roomName,
    roomJoin: true,
    canPublish: true,
    canPublishData: true,
    canSubscribe: true,
  };
  at.addGrant(grant);

  if (agentName) {
    at.roomConfig = new RoomConfiguration({
      agents: [{ agentName }],
    });
  }

  return at.toJwt();
}
