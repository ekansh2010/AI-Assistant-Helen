import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import { rejectCrossOrigin } from '@/lib/same-origin';

const CONFIG_FILE_PATH = path.join(process.cwd(), 'user_config.json');

export async function POST(request: Request) {
  const blocked = rejectCrossOrigin(request);
  if (blocked) return blocked;

  try {
    const data = await request.json();

    // Validating basic structure
    if (!data.user_name || !data.api_keys) {
      return NextResponse.json({ error: 'Invalid configuration data' }, { status: 400 });
    }

    // Write atomically so the Python agent never reads a half-written file
    const tmpPath = `${CONFIG_FILE_PATH}.tmp`;
    fs.writeFileSync(tmpPath, JSON.stringify(data, null, 2), 'utf-8');
    fs.renameSync(tmpPath, CONFIG_FILE_PATH);

    return NextResponse.json({ success: true });
  } catch (error) {
    console.error('Failed to save config:', error);
    return NextResponse.json({ error: 'Failed to save configuration' }, { status: 500 });
  }
}

export async function GET(request: Request) {
  const blocked = rejectCrossOrigin(request);
  if (blocked) return blocked;

  try {
    if (fs.existsSync(CONFIG_FILE_PATH)) {
      const fileContent = fs.readFileSync(CONFIG_FILE_PATH, 'utf-8');
      const config = JSON.parse(fileContent);

      // Return full config for settings page (server is bound to localhost only, see package.json)
      return NextResponse.json(
        { exists: true, ...config },
        { headers: { 'Cache-Control': 'no-store' } }
      );
    }
    return NextResponse.json({ exists: false });
  } catch (error) {
    console.error('Failed to read config:', error);
    return NextResponse.json({ exists: false });
  }
}

export async function DELETE(request: Request) {
  const blocked = rejectCrossOrigin(request);
  if (blocked) return blocked;

  try {
    if (fs.existsSync(CONFIG_FILE_PATH)) {
      fs.unlinkSync(CONFIG_FILE_PATH);
      return NextResponse.json({ success: true });
    }
    return NextResponse.json({ error: 'Config file not found' }, { status: 404 });
  } catch (error) {
    console.error('Failed to delete config:', error);
    return NextResponse.json({ error: 'Failed to delete configuration' }, { status: 500 });
  }
}
