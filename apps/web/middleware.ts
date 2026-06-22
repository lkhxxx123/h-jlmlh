import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/login"];

export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (PUBLIC.some((p) => pathname.startsWith(p))) return NextResponse.next();

  // Token presence check only — actual JWT verification happens server-side.
  const hasAccess = req.cookies.get("jlmlh.access")?.value;
  // Note: we use localStorage on client, so this middleware can't see it.
  // For SSR protection we'd need to also store tokens in cookies. For MVP,
  // we accept that the first paint may briefly show protected pages; the
  // AuthProvider will redirect on the client when me() fails.
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|api).*)"],
};
