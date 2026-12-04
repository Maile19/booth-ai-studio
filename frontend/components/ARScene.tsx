
import React from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls, Box } from '@react-three/drei';

export default function ARScene({ projectId }: { projectId: string }) {
  return (
    <div style={{ height: '100vh', width: '100vw' }}>
      <Canvas>
        <ambientLight />
        <OrbitControls />
        <Box args={[1, 1, 1]} />
      </Canvas>
    </div>
  );
}
