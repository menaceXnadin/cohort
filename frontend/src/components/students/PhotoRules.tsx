import React from 'react';
import { Warning16Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';

/** What a student's photo must look like, and why it matters. */
const PhotoRules: React.FC<{ many?: boolean }> = ({ many = false }) => (
  <MessageBar tone="warning" icon={<Warning16Regular />}>
    <p className="font-semibold">{many ? 'Use photos taken in the last 6 months' : 'Use a photo taken in the last 6 months'}</p>
    <p className="mt-0.5">
      When a student registers their face, it is compared with this photo. If the photo is old and they look different now, the registration is refused.
    </p>
    <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-text-secondary">
      <li>Only the student in the picture, looking straight at the camera</li>
      <li>Sharp and in good light, with the whole face visible</li>
      <li>No sunglasses, mask or hat</li>
    </ul>
  </MessageBar>
);

export default PhotoRules;
