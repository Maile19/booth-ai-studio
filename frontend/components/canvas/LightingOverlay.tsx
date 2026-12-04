
import React from 'react';
import { Rect } from 'react-konva';

export const LightingOverlay = ({ preset }: { preset: string }) => {
  const tints: { [key: string]: string } = {
    'expo_bright': 'rgba(255, 255, 255, 0.1)',
    'warm_gallery': 'rgba(255, 200, 100, 0.2)',
    'tech_neon': 'rgba(100, 200, 255, 0.2)',
    'daylight_atrium': 'rgba(200, 220, 255, 0.15)',
  };
  return <Rect width={5000} height={5000} fill={tints[preset] || 'transparent'} listening={false} />;
};
