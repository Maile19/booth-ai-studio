
"use client";
import dynamic from 'next/dynamic';

const ARScene = dynamic(() => import('@/components/ARScene'), { ssr: false });

export default function ARPage({ params }: { params: { id: string } }) {
  return <ARScene projectId={params.id} />;
}
