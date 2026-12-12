"use client";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Splash } from "@/components/Splash";
import { HOME, useSession } from "@/lib/session";

export default function Home() {
  const { me, loading } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (!loading) router.replace(me ? HOME[me.role] : "/login");
  }, [me, loading, router]);
  return <Splash />;
}
