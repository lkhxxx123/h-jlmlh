"use client";
import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { conversationsApi } from "@/lib/api/conversations";

export default function HomePage() {
  const router = useRouter();
  const { data } = useQuery({
    queryKey: ["conversations"],
    queryFn: conversationsApi.list,
  });
  useEffect(() => {
    if (data && data.length > 0) {
      router.replace(`/chat/${data[0].id}`);
    }
  }, [data, router]);
  return (
    <div className="flex h-full min-h-0 items-center justify-center text-muted-foreground">
      点击左侧"+ 新建会话"开始
    </div>
  );
}
