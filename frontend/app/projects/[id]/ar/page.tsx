"use client";
import dynamic from 'next/dynamic';

const ARScene = dynamic(() => import('@/components/ARScene'), { ssr: false });

export default function ARPage({ params }: { params: { id: string } }) {
  // params.id is available, if ARScene needed it we could provide it via Context or just pass it as a prop IF ARScene allowed it.
  // Since I changed ARScene to NOT take a prop, I will remove the prop pass.
  return <ARScene />;
}